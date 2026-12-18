from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app import models

# Banco SQLite temporário em arquivo local só para testes
SQLALCHEMY_DATABASE_URL = "sqlite:///./test_delivery.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


# Faz a API usar o banco de teste em vez do delivery.db real
app.dependency_overrides[get_db] = override_get_db
client = TestClient(app)


def setup_function():
    # Recria as tabelas limpas antes de cada teste
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def test_restaurante_fechado_nao_aparece_na_vitrine():
    db = TestingSessionLocal()

    # Arrange: cria um dono e dois restaurantes no MESMO ponto geográfico
    dono = models.User(
        name="Dono Teste",
        email="dono@teste.com",
        password_hash="123",
        phone="16999999999",
        role="restaurant_owner",
    )
    db.add(dono)
    db.commit()
    db.refresh(dono)

    rest_aberto = models.Restaurant(
        owner_id=dono.id,
        name="Pizzaria Aberta",
        address="Rua A, 10",
        latitude=-21.1775,
        longitude=-47.8103,
        delivery_radius_km=5.0,
        delivery_fee=5.00,
        is_open=True,
    )
    rest_fechado = models.Restaurant(
        owner_id=dono.id,
        name="Pizzaria Fechada",
        address="Rua B, 20",
        latitude=-21.1775,
        longitude=-47.8103,
        delivery_radius_km=5.0,
        delivery_fee=5.00,
        is_open=False,
    )
    db.add_all([rest_aberto, rest_fechado])
    db.commit()
    db.close()

    # Act: cliente busca restaurantes na mesma coordenada
    response = client.get("/restaurants/nearby?lat=-21.1775&lng=-47.8103")

    # Assert: só o restaurante aberto pode retornar
    assert response.status_code == 200
    dados = response.json()
    assert len(dados) == 1
    assert dados[0]["name"] == "Pizzaria Aberta"

def criar_cenario_base(db, is_open=True, product_available=True):
    """Função auxiliar para não repetir o setup em cada teste."""
    dono = models.User(
        name="Dono Teste",
        email="dono@teste.com",
        password_hash="123",
        phone="16999999999",
        role="restaurant_owner",
    )
    cliente = models.User(
        name="Cliente Teste",
        email="cliente@teste.com",
        password_hash="123",
        phone="16988888888",
        role="customer",
    )
    db.add_all([dono, cliente])
    db.commit()
    db.refresh(dono)
    db.refresh(cliente)

    restaurante = models.Restaurant(
        owner_id=dono.id,
        name="Pizzaria Central",
        address="Rua A, 10",
        latitude=-21.1775,
        longitude=-47.8103,
        delivery_radius_km=5.0,
        delivery_fee=5.00,
        is_open=is_open,
    )
    db.add(restaurante)
    db.commit()
    db.refresh(restaurante)

    produto = models.Product(
        restaurant_id=restaurante.id,
        name="Pizza Margherita",
        description="Molho de tomate, mussarela e manjericão",
        price=50.00,
        is_available=product_available,
    )
    db.add(produto)
    db.commit()
    db.refresh(produto)

    return cliente.id, restaurante.id, produto.id

def test_criar_pedido_sucesso_calcula_totais():
    db = TestingSessionLocal()
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)
    db.close()

    payload = {
        "customer_id": cliente_id,
        "restaurant_id": restaurante_id,
        "delivery_address": "Av. Teste, 100",
        "delivery_lat": -21.1780,
        "delivery_lng": -47.8110,
        "items": [{"product_id": produto_id, "quantity": 2}],
    }
    headers = {"Idempotency-Key": "chave-unica-001"}

    response = client.post("/orders", json=payload, headers=headers)

    assert response.status_code == 201
    dados = response.json()
    assert dados["status"] == "awaiting_acceptance"
    assert dados["payment_status"] == "held"  # valor retido
    assert dados["items_total"] == "100.00"
    assert dados["delivery_fee"] == "5.00"
    assert dados["grand_total"] == "105.00"
    assert len(dados["items"]) == 1
    assert dados["items"][0]["quantity"] == 2

def test_criar_pedido_idempotencia_evita_duplicidade():
    db = TestingSessionLocal()
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)
    db.close()

    payload = {
        "customer_id": cliente_id,
        "restaurant_id": restaurante_id,
        "delivery_address": "Av. Teste, 100",
        "delivery_lat": -21.1780,
        "delivery_lng": -47.8110,
        "items": [{"product_id": produto_id, "quantity": 1}],
    }
    headers = {"Idempotency-Key": "chave-duplo-clique"}

    # Simula dois cliques seguidos enviando a mesma chave
    resp1 = client.post("/orders", json=payload, headers=headers)
    resp2 = client.post("/orders", json=payload, headers=headers)

    assert resp1.status_code == 201
    assert resp2.status_code == 201
    # Deve devolver exatamente o MESMO pedido
    assert resp1.json()["id"] == resp2.json()["id"]

    # Confirma no banco que existe apenas 1 pedido gravado
    db = TestingSessionLocal()
    total_pedidos = db.query(models.Order).count()
    db.close()
    assert total_pedidos == 1

def test_criar_pedido_sem_chave_idempotencia_retorna_erro():
    db = TestingSessionLocal()
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)
    db.close()

    payload = {
        "customer_id": cliente_id,
        "restaurant_id": restaurante_id,
        "delivery_address": "Av. Teste, 100",
        "delivery_lat": -21.1780,
        "delivery_lng": -47.8110,
        "items": [{"product_id": produto_id, "quantity": 1}],
    }

    # Envia SEM o header Idempotency-Key
    response = client.post("/orders", json=payload)

    assert response.status_code == 422

def test_criar_pedido_fora_do_raio_retorna_erro():
    db = TestingSessionLocal()
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)
    db.close()

    payload = {
        "customer_id": cliente_id,
        "restaurant_id": restaurante_id,
        "delivery_address": "Endereço Longe, 999",
        "delivery_lat": -21.2500,
        "delivery_lng": -47.9000,
        "items": [{"product_id": produto_id, "quantity": 1}],
    }
    headers = {"Idempotency-Key": "chave-fora-raio"}

    response = client.post("/orders", json=payload, headers=headers)

    assert response.status_code == 400
    assert "fora do raio" in response.json()["detail"].lower()

def test_criar_pedido_produto_indisponivel_retorna_erro():
    db = TestingSessionLocal()
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db, product_available=False)
    db.close()

    payload = {
        "customer_id": cliente_id,
        "restaurant_id": restaurante_id,
        "delivery_address": "Av. Teste, 100",
        "delivery_lat": -21.1780,
        "delivery_lng": -47.8110,
        "items": [{"product_id": produto_id, "quantity": 1}],
    }
    headers = {"Idempotency-Key": "chave-produto-indisponivel"}

    response = client.post("/orders", json=payload, headers=headers)

    assert response.status_code == 400
    assert "indisponível" in response.json()["detail"].lower()

def test_dispatch_pedido_marketplace_atualiza_status():
    db = TestingSessionLocal()
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)
    db.close()

    # 1. Cria o pedido normalmente
    payload = {
        "customer_id": cliente_id,
        "restaurant_id": restaurante_id,
        "delivery_address": "Av. Teste, 100",
        "delivery_lat": -21.1780,
        "delivery_lng": -47.8110,
        "items": [{"product_id": produto_id, "quantity": 1}],
    }
    headers = {"Idempotency-Key": "chave-dispatch-001"}

    resp_create = client.post("/orders", json=payload, headers=headers)
    assert resp_create.status_code == 201
    order_id = resp_create.json()["id"]
    assert resp_create.json()["logistics_type"] == "MARKETPLACE"

    # 2. Restaurante aciona "Saiu para entrega"
    resp_dispatch = client.post(f"/orders/{order_id}/dispatch")

    assert resp_dispatch.status_code == 200
    dados = resp_dispatch.json()
    assert dados["status"] == "out_for_delivery"
    assert dados["logistics_type"] == "MARKETPLACE"