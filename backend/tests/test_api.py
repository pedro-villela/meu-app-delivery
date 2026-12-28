from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import pytest

from app.database import Base, get_db
from app.main import app
from app import models

# Banco SQLite temporário em arquivo local só para testes
SQLALCHEMY_DATABASE_URL = "sqlite:///./test_delivery.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture
def db():
    session = TestingSessionLocal()  # use o mesmo nome da sua SessionLocal de teste
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()

app.dependency_overrides[get_db] = override_get_db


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

def test_us03_aceitar_pedido_dentro_do_sla(db):
    """Restaurante aceita o pedido antes de expirar o SLA de 5 minutos."""
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    res_create = client.post(
        "/orders",
        headers={"Idempotency-Key": "us03-accept-01"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua B, 20",
            "delivery_lat": -21.178,
            "delivery_lng": -47.811,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    assert res_create.status_code == 201
    order_id = res_create.json()["id"]

    res_accept = client.post(
        f"/orders/{order_id}/accept",
        json={"prep_time_minutes": 40},
    )
    assert res_accept.status_code == 200
    data = res_accept.json()
    assert data["status"] == "preparing"
    assert data["prep_time_minutes"] == 40


def test_us03_recusar_pedido_estorna_pagamento(db):
    """Restaurante recusa o pedido e o valor retido é estornado."""
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    res_create = client.post(
        "/orders",
        headers={"Idempotency-Key": "us03-reject-01"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua B, 20",
            "delivery_lat": -21.178,
            "delivery_lng": -47.811,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = res_create.json()["id"]

    res_reject = client.post(f"/orders/{order_id}/reject")
    assert res_reject.status_code == 200
    data = res_reject.json()
    assert data["status"] == "rejected_by_restaurant"
    assert data["payment_status"] == "refunded"


def test_us03_expiracao_sla_ao_listar_pedidos_e_log_evento(db):
    """Se o SLA de 5 minutos expirou, listar pedidos cancela, estorna e registra o evento."""
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    res_create = client.post(
        "/orders",
        headers={"Idempotency-Key": "us03-expire-list-01"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua B, 20",
            "delivery_lat": -21.178,
            "delivery_lng": -47.811,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = res_create.json()["id"]

    # Simula que o prazo de SLA já venceu há 1 minuto
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    order.sla_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    res_list = client.get(f"/restaurants/{restaurante_id}/orders")
    assert res_list.status_code == 200
    orders = res_list.json()
    pedido = next(o for o in orders if o["id"] == order_id)
    assert pedido["status"] == "Cancelado por Expiração"
    assert pedido["payment_status"] == "refunded"

    # Verifica se o evento foi gravado na tabela order_events
    eventos = db.query(models.OrderEvent).filter(models.OrderEvent.order_id == order_id).all()
    assert len(eventos) == 1
    assert eventos[0].event_type == "sla_expired"


def test_us03_impedir_aceite_apos_expiracao_sla(db):
    """Tentar aceitar um pedido com SLA vencido retorna erro 400, cancela e estorna."""
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    res_create = client.post(
        "/orders",
        headers={"Idempotency-Key": "us03-expire-accept-01"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua B, 20",
            "delivery_lat": -21.178,
            "delivery_lng": -47.811,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = res_create.json()["id"]

    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    order.sla_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    db.commit()

    res_accept = client.post(
        f"/orders/{order_id}/accept",
        json={"prep_time_minutes": 30},
    )
    assert res_accept.status_code == 400

    db.refresh(order)
    assert order.status == "Cancelado por Expiração"
    assert order.payment_status == "refunded"

# ==========================================
# TESTES DA US-04: Sincronia de Preparo e Busca de Entregador
# ==========================================

def test_us04_aceite_full_30min_agenda_despacho_para_20min(db):
    restaurante = models.Restaurant(
        name="Pizzaria US04",
        owner_id=1,
        address="Rua Teste, 123",
        latitude=-23.5505,
        longitude=-46.6333,
        delivery_radius_km=5.0,
        is_open=True,
    )
    db.add(restaurante)
    db.commit()
    db.refresh(restaurante)

    pedido = models.Order(
        customer_id=1,
        restaurant_id=restaurante.id,
        status="awaiting_acceptance",
        items_total=50.00,
        delivery_fee=5.00,
        grand_total=55.00,
        delivery_address="Av. Cliente, 456",
        delivery_lat=-23.5510,
        delivery_lng=-46.6340,
        logistics_type="FULL",
        sla_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db.add(pedido)
    db.commit()
    db.refresh(pedido)

    response = client.post(
        f"/orders/{pedido.id}/accept",
        json={"prep_time_minutes": 30},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "preparing"
    assert data["dispatch_triggered"] is False
    assert data["accepted_at"] is not None
    assert data["dispatch_at"] is not None

    accepted_at = datetime.fromisoformat(data["accepted_at"].replace("Z", "+00:00"))
    dispatch_at = datetime.fromisoformat(data["dispatch_at"].replace("Z", "+00:00"))
    diff_minutes = (dispatch_at - accepted_at).total_seconds() / 60

    # 30 min de preparo - 10 min de deslocamento = 20 min de espera
    assert abs(diff_minutes - 20) < 0.1


def test_us04_aceite_full_preparo_menor_que_deslocamento_dispara_imediato(db):
    restaurante = models.Restaurant(
        name="Lanchonete Rapida US04",
        owner_id=1,
        address="Rua Teste, 123",
        latitude=-23.5505,
        longitude=-46.6333,
        delivery_radius_km=5.0,
        is_open=True,
    )
    db.add(restaurante)
    db.commit()
    db.refresh(restaurante)

    pedido = models.Order(
        customer_id=1,
        restaurant_id=restaurante.id,
        status="awaiting_acceptance",
        items_total=30.00,
        delivery_fee=5.00,
        grand_total=35.00,
        delivery_address="Av. Cliente, 456",
        delivery_lat=-23.5510,
        delivery_lng=-46.6340,
        logistics_type="FULL",
        sla_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db.add(pedido)
    db.commit()
    db.refresh(pedido)

    response = client.post(
        f"/orders/{pedido.id}/accept",
        json={"prep_time_minutes": 5},
    )
    assert response.status_code == 200
    data = response.json()

    accepted_at = datetime.fromisoformat(data["accepted_at"].replace("Z", "+00:00"))
    dispatch_at = datetime.fromisoformat(data["dispatch_at"].replace("Z", "+00:00"))
    diff_minutes = (dispatch_at - accepted_at).total_seconds() / 60

    # max(0, 5 - 10) = 0 min (sem tempo negativo)
    assert abs(diff_minutes - 0) < 0.1


def test_us04_aceite_marketplace_nao_agenda_despacho(db):
    restaurante = models.Restaurant(
        name="Restaurante Proprio US04",
        owner_id=1,
        address="Rua Teste, 123",
        latitude=-23.5505,
        longitude=-46.6333,
        delivery_radius_km=5.0,
        is_open=True,
    )
    db.add(restaurante)
    db.commit()
    db.refresh(restaurante)

    pedido = models.Order(
        customer_id=1,
        restaurant_id=restaurante.id,
        status="awaiting_acceptance",
        items_total=40.00,
        delivery_fee=7.00,
        grand_total=47.00,
        delivery_address="Av. Cliente, 456",
        delivery_lat=-23.5510,
        delivery_lng=-46.6340,
        logistics_type="MARKETPLACE",
        sla_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    db.add(pedido)
    db.commit()
    db.refresh(pedido)

    response = client.post(
        f"/orders/{pedido.id}/accept",
        json={"prep_time_minutes": 30},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "preparing"
    assert data["dispatch_at"] is None

# ============================================================
# TESTES US-05 | Confirmação de Entrega via Código PIN
# ============================================================


def test_us05_dispatch_gera_pin_4_digitos(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "us05-pin-gen-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    assert resp_order.status_code == 201
    order_id = resp_order.json()["id"]

    # Despacha o pedido
    resp_dispatch = client.post(f"/orders/{order_id}/dispatch")
    assert resp_dispatch.status_code == 200
    data = resp_dispatch.json()

    assert data["status"] == "out_for_delivery"
    assert data["delivery_pin"] is not None
    assert len(data["delivery_pin"]) == 4
    assert data["delivery_pin"].isdigit()


def test_us05_confirmar_entrega_sucesso(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "us05-success-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = resp_order.json()["id"]
    pin = client.post(f"/orders/{order_id}/dispatch").json()["delivery_pin"]

    # Entregador no mesmo ponto de entrega (distância ~0m) com PIN correto
    resp_deliver = client.post(
        f"/orders/{order_id}/deliver",
        json={
            "pin": pin,
            "driver_lat": -21.1775,
            "driver_lng": -47.8103,
        },
    )
    assert resp_deliver.status_code == 200
    data = resp_deliver.json()
    assert data["status"] == "Concluído"
    assert data["payment_status"] == "released"
    assert data["delivered_at"] is not None


def test_us05_bloqueia_entrega_fora_do_raio_100m(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "us05-gps-fail-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = resp_order.json()["id"]
    pin = client.post(f"/orders/{order_id}/dispatch").json()["delivery_pin"]

    # Coordenada distante (~500m a mais)
    resp_deliver = client.post(
        f"/orders/{order_id}/deliver",
        json={
            "pin": pin,
            "driver_lat": -21.1825,
            "driver_lng": -47.8103,
        },
    )
    assert resp_deliver.status_code == 400
    assert "raio permitido" in resp_deliver.json()["detail"]


def test_us05_rejeita_pin_invalido(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "us05-bad-pin-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = resp_order.json()["id"]
    pin = client.post(f"/orders/{order_id}/dispatch").json()["delivery_pin"]
    wrong_pin = "0000" if pin != "0000" else "9999"

    resp_deliver = client.post(
        f"/orders/{order_id}/deliver",
        json={
            "pin": wrong_pin,
            "driver_lat": -21.1775,
            "driver_lng": -47.8103,
        },
    )
    assert resp_deliver.status_code == 400
    assert "inválido" in resp_deliver.json()["detail"]


def test_us05_rate_limit_apos_5_tentativas(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "us05-ratelimit-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    order_id = resp_order.json()["id"]
    pin = client.post(f"/orders/{order_id}/dispatch").json()["delivery_pin"]
    wrong_pin = "0000" if pin != "0000" else "9999"

    # Faz 5 tentativas erradas
    for _ in range(5):
        resp_err = client.post(
            f"/orders/{order_id}/deliver",
            json={
                "pin": wrong_pin,
                "driver_lat": -21.1775,
                "driver_lng": -47.8103,
            },
        )
        assert resp_err.status_code == 400

    # A 6ª tentativa deve ser bloqueada (429) mesmo com o PIN correto
    resp_blocked = client.post(
        f"/orders/{order_id}/deliver",
        json={
            "pin": pin,
            "driver_lat": -21.1775,
            "driver_lng": -47.8103,
        },
    )
    assert resp_blocked.status_code == 429

# ============================================================
# TESTES US-08 | Fluxo Financeiro (Split de Pagamento)
# ============================================================


def test_split_marketplace_12_porcento(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    # Pizza: R$ 50,00 | Frete: R$ 5,00 | Total: R$ 55,00
    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "split-mkt-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    assert resp_order.status_code == 201
    order_id = resp_order.json()["id"]
    pin = client.post(f"/orders/{order_id}/dispatch").json()["delivery_pin"]

    resp_deliver = client.post(
        f"/orders/{order_id}/deliver",
        json={"pin": pin, "driver_lat": -21.1775, "driver_lng": -47.8103},
    )
    assert resp_deliver.status_code == 200
    data = resp_deliver.json()

    # 12% de 50,00 = 6,00 | Restaurante = 44,00 + 5,00 = 49,00 | Entregador = 0,00
    assert Decimal(str(data["platform_fee"])) == Decimal("6.00")
    assert Decimal(str(data["restaurant_payout"])) == Decimal("49.00")
    assert Decimal(str(data["driver_payout"])) == Decimal("0.00")


def test_split_full_27_porcento(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    # Altera o restaurante para logística FULL antes do pedido
    rest = db.query(models.Restaurant).filter(models.Restaurant.id == restaurante_id).first()
    rest.logistics_type = "FULL"
    db.commit()

    # Pizza: R$ 50,00 | Frete: R$ 5,00 | Total: R$ 55,00
    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "split-full-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Rua A, 10",
            "delivery_lat": -21.1775,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    assert resp_order.status_code == 201
    order_id = resp_order.json()["id"]
    pin = client.post(f"/orders/{order_id}/dispatch").json()["delivery_pin"]

    resp_deliver = client.post(
        f"/orders/{order_id}/deliver",
        json={"pin": pin, "driver_lat": -21.1775, "driver_lng": -47.8103},
    )
    assert resp_deliver.status_code == 200
    data = resp_deliver.json()

    # 27% de 50,00 = 13,50 | Restaurante = 36,50 | Entregador = 5,00
    assert Decimal(str(data["platform_fee"])) == Decimal("13.50")
    assert Decimal(str(data["restaurant_payout"])) == Decimal("36.50")
    assert Decimal(str(data["driver_payout"])) == Decimal("5.00")

# ============================================================
# TESTES US-06 | Entrega pela Plataforma (Logística Full)
# ============================================================


def test_us06_frete_full_calculado_por_distancia(db):
    cliente_id, restaurante_id, produto_id = criar_cenario_base(db)

    rest = db.query(models.Restaurant).filter(models.Restaurant.id == restaurante_id).first()
    rest.logistics_type = "FULL"
    rest.delivery_radius_km = 10.0
    db.commit()

    # Ponto a ~4 km do restaurante (-21.1775, -47.8103 -> -21.2135, -47.8103)
    resp_order = client.post(
        "/orders",
        headers={"Idempotency-Key": "us06-full-dist-001"},
        json={
            "customer_id": cliente_id,
            "restaurant_id": restaurante_id,
            "delivery_address": "Av. Distante, 400",
            "delivery_lat": -21.2135,
            "delivery_lng": -47.8103,
            "items": [{"product_id": produto_id, "quantity": 1}],
        },
    )
    assert resp_order.status_code == 201
    data = resp_order.json()

    # ~4 km: base R$ 5,00 + (4 * R$ 2,00) = ~R$ 13,00
    assert data["logistics_type"] == "FULL"
    assert Decimal(str(data["delivery_fee"])) > Decimal("12.00")
    assert Decimal(str(data["delivery_fee"])) < Decimal("14.00")