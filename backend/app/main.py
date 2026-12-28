import random
import math
import asyncio
import logging

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from sqlalchemy.orm import Session

from . import models, schemas
from .database import Base, engine, get_db, SessionLocal
from .geo import calculate_distance_km, calculate_full_delivery_fee

AVG_TRAVEL_TIME_MINUTES = 10

logger = logging.getLogger(__name__)

async def monitor_sla_expiration():
    while True:
        db = SessionLocal()
        try:
            now = datetime.now(timezone.utc)
            expired_orders = (
                db.query(models.Order)
                .filter(
                    models.Order.status == "awaiting_acceptance",
                    models.Order.sla_expires_at != None,
                    models.Order.sla_expires_at < now,
                )
                .all()
            )
            for order in expired_orders:
                order.status = "Cancelado por Expiração"
                order.payment_status = "refunded"
                # Registra o evento de expiração no histórico para auditoria
                evento = models.OrderEvent(
                        order_id=order.id,
                        event_type="sla_expired",
                        description=f"Pedido #{order.id} cancelado automaticamente após expirar o SLA de 5 minutos. Estorno disparado.",
                )
                db.add(evento)
                logger.info(f"[EVENTO] Pedido #{order.id} cancelado por expiração de SLA. Estorno disparado.")

            if expired_orders:
                db.commit()
        finally:
            db.close()
        await asyncio.sleep(5)

async def monitor_dispatch_sync():
    """Dispara a busca de entregador perto do fim do preparo (US-04)."""
    while True:
        db = SessionLocal()
        try:
            now = datetime.now(timezone.utc)
            orders = (
                db.query(models.Order)
                .filter(
                    models.Order.status == "preparing",
                    models.Order.logistics_type == "FULL",
                    models.Order.dispatch_triggered == False,
                    models.Order.dispatch_at.isnot(None),
                )
                .all()
            )
            for order in orders:
                dispatch_time = order.dispatch_at.replace(tzinfo=timezone.utc)
                if now >= dispatch_time:
                    order.dispatch_triggered = True
                    order.status = "searching_driver"
                    evento = models.OrderEvent(
                        order_id=order.id,
                        event_type="dispatch_triggered",
                        description=(
                            f"Despacho automático acionado para o pedido #{order.id} "
                            f"({AVG_TRAVEL_TIME_MINUTES} min antes do fim do preparo)."
                        ),
                    )
                    db.add(evento)
                    db.commit()
        finally:
            db.close()
        await asyncio.sleep(0.5)  # RNF: latência inferior a 1 segundo

@asynccontextmanager
async def lifespan(app: FastAPI):
    sla_task = asyncio.create_task(monitor_sla_expiration())
    dispatch_task = asyncio.create_task(monitor_dispatch_sync())
    yield
    sla_task.cancel()
    dispatch_task.cancel()

app = FastAPI(lifespan=lifespan)

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Meu App Delivery API", version="0.1.0")

@app.get("/")
def health_check():
    return {"status": "online", "message": "API do Delivery rodando!"}


# 1. Cadastro básico de usuário (para vincular dono ao restaurante)
@app.post("/users", response_model=schemas.UserResponse, status_code=201)
def create_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == user.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="E-mail já cadastrado.")

    new_user = models.User(
        name=user.name,
        email=user.email,
        password_hash=user.password,
        phone=user.phone,
        role=user.role,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user

# 2. Listar usuários castrados
@app.get("/users", response_model=list[schemas.UserResponse])
def list_users(db: Session = Depends(get_db)):
    return db.query(models.User).all()


# 3. Cadastro de Restaurante
@app.post("/restaurants", response_model=schemas.RestaurantResponse, status_code=201)
def create_restaurant(restaurant: schemas.RestaurantCreate, db: Session = Depends(get_db)):
    owner = db.query(models.User).filter(models.User.id == restaurant.owner_id).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Usuário proprietário não encontrado.")

    new_restaurant = models.Restaurant(**restaurant.model_dump())
    db.add(new_restaurant)
    db.commit()
    db.refresh(new_restaurant)
    return new_restaurant


# 4. US-01: Vitrine de Restaurantes por Raio
@app.get("/restaurants/nearby", response_model=list[schemas.RestaurantResponse])
def list_nearby_restaurants(
    lat: float = Query(..., description="Latitude do cliente"),
    lng: float = Query(..., description="Longitude do cliente"),
    db: Session = Depends(get_db),
):
    active_restaurants = (
        db.query(models.Restaurant)
        .filter(models.Restaurant.is_open == True)
        .all()
    )

    eligible = []
    for rest in active_restaurants:
        dist = calculate_distance_km(lat, lng, rest.latitude, rest.longitude)
        if dist <= rest.delivery_radius_km:
            rest_data = schemas.RestaurantResponse.model_validate(rest)
            rest_data.distance_km = dist
            eligible.append(rest_data)

    eligible.sort(key=lambda r: r.distance_km)
    return eligible

# --- Cardápio ---
@app.post(
    "/restaurants/{restaurant_id}/products",
    response_model=schemas.ProductResponse,
    status_code=201,
)
def create_product(
    restaurant_id: int,
    product: schemas.ProductCreate,
    db: Session = Depends(get_db),
):
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.id == restaurant_id).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurante não encontrado.")

    if product.price <= 0:
        raise HTTPException(status_code=400, detail="O preço do produto deve ser maior que zero.")

    new_product = models.Product(
        restaurant_id=restaurant_id,
        **product.model_dump(),
    )
    db.add(new_product)
    db.commit()
    db.refresh(new_product)
    return new_product


@app.get(
    "/restaurants/{restaurant_id}/products",
    response_model=list[schemas.ProductResponse],
)
def list_products(restaurant_id: int, db: Session = Depends(get_db)):
    return (
        db.query(models.Product)
        .filter(
            models.Product.restaurant_id == restaurant_id,
            models.Product.is_available == True,
        )
        .all()
    )

# --- US-02 e US-07: Checkout / Criação de Pedido ---
@app.post("/orders", response_model=schemas.OrderResponse, status_code=201)
def create_order(order: schemas.OrderCreate, 
                 idempotency_key: str = Header(..., alias="Idempotency-Key"),
                 db: Session = Depends(get_db)
):
    # 0. Verifica se essa tentativa de checkout já foi processada (Idempotência)
    existing_order = (
        db.query(models.Order)
        .filter(models.Order.idempotency_key == idempotency_key)
        .first()
    )
    if existing_order:
        return existing_order
    
    # 1. Valida cliente
    customer = db.query(models.User).filter(models.User.id == order.customer_id).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")

    # 2. Valida restaurante (existe e está aberto)
    restaurant = db.query(models.Restaurant).filter(models.Restaurant.id == order.restaurant_id).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurante não encontrado.")
    if not restaurant.is_open:
        raise HTTPException(status_code=400, detail="Restaurante está fechado no momento.")

    # 3. Valida raio de entrega (reutilizando a regra da US-01)
    dist = calculate_distance_km(
        order.delivery_lat, order.delivery_lng, restaurant.latitude, restaurant.longitude
    )
    if dist > restaurant.delivery_radius_km:
        raise HTTPException(status_code=400, detail="Endereço fora do raio de entrega do restaurante.")

    # 4. Valida carrinho
    if not order.items:
        raise HTTPException(status_code=400, detail="O pedido deve ter pelo menos um item.")

    items_total = Decimal("0.00")
    order_items_to_save = []

    for item in order.items:
        if item.quantity <= 0:
            raise HTTPException(status_code=400, detail="A quantidade de cada item deve ser maior que zero.")

        product = (
            db.query(models.Product)
            .filter(
                models.Product.id == item.product_id,
                models.Product.restaurant_id == restaurant.id,
            )
            .first()
        )
        if not product:
            raise HTTPException(
                status_code=404,
                detail=f"Produto {item.product_id} não encontrado neste restaurante.",
            )
        if not product.is_available:
            raise HTTPException(
                status_code=400,
                detail=f"Produto '{product.name}' está indisponível no momento.",
            )

        # Congela o preço atual do banco (segurança contra alteração de preço pelo cliente)
        subtotal = product.price * item.quantity
        items_total += subtotal

        order_items_to_save.append(
            models.OrderItem(
                product_id=product.id,
                quantity=item.quantity,
                unit_price=product.price,
            )
        )

    # 5. Calcula totais com a taxa fixa do restaurante (US-07 - Marketplace)
    if restaurant.logistics_type == "FULL":
        delivery_fee = calculate_full_delivery_fee(dist)
    else:
        delivery_fee = Decimal(str(restaurant.delivery_fee)).quantize(Decimal("0.01"))

    grand_total = items_total + delivery_fee

    new_order = models.Order(
        customer_id=customer.id,
        restaurant_id=restaurant.id,
        status="awaiting_acceptance",
        idempotency_key=idempotency_key,
        logistics_type=restaurant.logistics_type,
        payment_status="held",

        items_total=items_total,
        delivery_fee=delivery_fee,
        grand_total=grand_total,
        delivery_address=order.delivery_address,
        delivery_lat=order.delivery_lat,
        delivery_lng=order.delivery_lng,
        items=order_items_to_save,
        sla_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )

    db.add(new_order)
    db.commit()
    db.refresh(new_order)
    return new_order

@app.post("/orders/{order_id}/dispatch", response_model=schemas.OrderResponse)
def dispatch_order(order_id: int, db: Session = Depends(get_db)):
    """Despacha o pedido para entrega (US-07: suporte a MARKETPLACE vs FULL)."""
    #Busca o pedido no banco pelo ID
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")
    
    #Atualiza o status garantindo que o pedido saiu para entrega
    order.status = "out_for_delivery"

    #Valida pin do entregador
    if not order.delivery_pin:
        order.delivery_pin = f"{random.randint(0, 9999):04d}"

    # Se for MARKETPLACE, não entra na fila de entregadores da plataforma
    if order.logistics_type == "MARKETPLACE":
        dispatched_to_fleet = False
    else:
        dispatched_to_fleet = True  # futuro: acionar fila de entregadores (FULL)

    db.commit()
    db.refresh(order)
    return order

@app.get("/restaurants/{restaurant_id}/orders", response_model=list[schemas.OrderResponse])
def list_restaurant_orders(restaurant_id: int, db: Session = Depends(get_db)):
    """Lista os pedidos de um restaurante e expira automaticamente os que passaram do SLA (US-03)."""
    # Busca todos os pedidos do restaurante, do mais recente para o mais antigo
    orders = (
        db.query(models.Order)
        .filter(models.Order.restaurant_id == restaurant_id)
        .order_by(models.Order.id.desc())
        .all()
    )
    now = datetime.now(timezone.utc)
    updated = False

    # Verifica se algum pedido aguardando aceite já estourou o prazo de SLA
    for order in orders:
        if order.status == "awaiting_acceptance" and order.sla_expires_at:
            expires = order.sla_expires_at.replace(tzinfo=timezone.utc)
            if now > expires:
                order.status = "Cancelado por Expiração"
                order.payment_status = "refunded"
                evento = models.OrderEvent(
                    order_id=order.id,
                    event_type="sla_expired",
                    description=f"Pedido #{order.id} cancelado automaticamente após expirar o SLA de 5 minutos. Estorno disparado.",
                )
                db.add(evento)
                updated = True

    # Só faz commit no banco se pelo menos um pedido tiver sido alterado
    if updated:
        db.commit()
    return orders

# Aceita um pedido dentro do prazo de SLA e inicia o preparo (US-03)
@app.post("/orders/{order_id}/accept", response_model=schemas.OrderResponse)
def accept_order(
    order_id: int,
    payload: schemas.OrderAccept,
    db: Session = Depends(get_db),
):
    """Aceita um pedido dentro do prazo de SLA e inicia o preparo (US-03)."""
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    # Garante que apenas pedidos pendentes de aceite possam ser aceitos
    if order.status != "awaiting_acceptance":
        raise HTTPException(status_code=400, detail="Pedido não está aguardando aceite.")

    # Validação de segurança caso o SLA tenha expirado antes da tarefa em background rodar
    if order.sla_expires_at:
        expires = order.sla_expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            order.status = "Cancelado por Expiração"
            order.payment_status = "refunded"
            db.commit()
            raise HTTPException(status_code=400, detail="SLA expirado. Pedido cancelado e estornado.")

    # Pedido aceito dentro do prazo: move para preparo e salva a estimativa de tempo
    order.status = "preparing"
    order.prep_time_minutes = payload.prep_time_minutes
    evento = models.OrderEvent(
        order_id=order.id,
        event_type="sla_expired",
        description=f"Pedido #{order.id} cancelado automaticamente após expirar o SLA de 5 minutos. Estorno disparado.",
    )

    # Tempo médio estimado de deslocamento do entregador até o restaurante (em minutos).
    # (melhoria futura): substituir este valor fixo por um cálculo dinâmico, como:
    # 1. Campo configurável por restaurante/região (ex: restaurant.avg_travel_time_minutes)
    # 2. Posição em tempo real dos entregadores disponíveis via Redis (consultas espaciais)
    # 3. ETA real com trânsito via API de roteamento (Google Maps, Mapbox ou OSRM)

    # Dentro de accept_order, após validar o SLA:
    now = datetime.now(timezone.utc)
    order.status = "preparing"
    order.prep_time_minutes = payload.prep_time_minutes
    order.accepted_at = now

    if order.logistics_type == "FULL":
        wait_minutes = max(0, payload.prep_time_minutes - AVG_TRAVEL_TIME_MINUTES)
        order.dispatch_at = now + timedelta(minutes=wait_minutes)
        order.dispatch_triggered = False

    db.add(evento)
    db.commit()
    db.refresh(order)
    return order

def calculate_distance_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calcula a distância em metros entre duas coordenadas (fórmula de Haversine)."""
    r = 6371000  # raio da Terra em metros
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


@app.post("/orders/{order_id}/reject", response_model=schemas.OrderResponse)
def reject_order(order_id: int, db: Session = Depends(get_db)):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    """Recusa manualmente um pedido aguardando aceite e dispara o estorno (US-03)."""
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    # Impede recusar pedidos que já foram aceitos, cancelados ou enviados
    if order.status != "awaiting_acceptance":
        raise HTTPException(status_code=400, detail="Apenas pedidos aguardando aceite podem ser recusados.")

    # Atualiza o status para recusado e libera o estorno do valor retido
    order.status = "rejected_by_restaurant"
    order.payment_status = "refunded"
    db.commit()
    db.refresh(order)
    return order

@app.get("/orders/{order_id}/events", response_model=list[schemas.OrderEventResponse])
def list_order_events(order_id: int, db: Session = Depends(get_db)):
    return (
        db.query(models.OrderEvent)
        .filter(models.OrderEvent.order_id == order_id)
        .order_by(models.OrderEvent.id.asc())
        .all()
    )
    """Consulta os eventos de um pedido pelo navegador ou nos testes"""

MAX_PIN_ATTEMPTS = 5
MAX_DELIVERY_DISTANCE_METERS = 100.0

@app.post("/orders/{order_id}/deliver", response_model=schemas.OrderResponse)
def confirm_delivery(
    order_id: int,
    payload: schemas.OrderDeliverRequest,
    db: Session = Depends(get_db),
):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    if order.status != "out_for_delivery":
        raise HTTPException(
            status_code=400,
            detail="Apenas pedidos em rota de entrega podem ser confirmados.",
        )

    # 1. Rate limiting contra tentativas excessivas de PIN
    if order.pin_attempts >= MAX_PIN_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Número máximo de tentativas excedido. Contate o suporte.",
        )

    # 2. Validação de proximidade de GPS (máx. 100 metros)
    distance = calculate_distance_meters(
        payload.driver_lat,
        payload.driver_lng,
        order.delivery_lat,
        order.delivery_lng,
    )
    if distance > MAX_DELIVERY_DISTANCE_METERS:
        raise HTTPException(
            status_code=400,
            detail=f"Entregador fora do raio permitido ({int(distance)}m de distância; máx. 100m).",
        )

    # 3. Validação do código PIN
    if payload.pin != order.delivery_pin:
        order.pin_attempts += 1
        db.commit()
        remaining = MAX_PIN_ATTEMPTS - order.pin_attempts
        raise HTTPException(
            status_code=400,
            detail=f"Código PIN inválido. Tentativas restantes: {remaining}.",
        )

    # 4. Sucesso: conclui o pedido, libera o repasse e registra evento
    order.status = "Concluído"
    order.payment_status = "released"
    order.delivered_at = datetime.now(timezone.utc)

    platform_fee, restaurant_payout, driver_payout = calculate_payment_split(
        order.items_total, order.delivery_fee, order.logistics_type
    )
    order.platform_fee = platform_fee
    order.restaurant_payout = restaurant_payout
    order.driver_payout = driver_payout

    evento = models.OrderEvent(
        order_id=order.id,
        event_type="order_delivered",
        description=f"Pedido #{order.id} entregue com sucesso via código PIN. Repasse liberado.",
    )
    db.add(evento)
    db.commit()
    db.refresh(order)
    return order

PLATFORM_FEE_MARKETPLACE = Decimal("0.12")
PLATFORM_FEE_FULL = Decimal("0.27")


def calculate_payment_split(
    items_total: Decimal, delivery_fee: Decimal, logistics_type: str
) -> tuple[Decimal, Decimal, Decimal]:
    """
    Calcula (platform_fee, restaurant_payout, driver_payout) com arredondamento monetário exato.
    """
    quant = Decimal("0.01")
    if logistics_type == "FULL":
        platform_fee = (items_total * PLATFORM_FEE_FULL).quantize(quant, rounding=ROUND_HALF_UP)
        restaurant_payout = (items_total - platform_fee).quantize(quant, rounding=ROUND_HALF_UP)
        driver_payout = delivery_fee.quantize(quant, rounding=ROUND_HALF_UP)
    else:  # MARKETPLACE
        platform_fee = (items_total * PLATFORM_FEE_MARKETPLACE).quantize(quant, rounding=ROUND_HALF_UP)
        restaurant_payout = (items_total - platform_fee + delivery_fee).quantize(
            quant, rounding=ROUND_HALF_UP
        )
        driver_payout = Decimal("0.00")

    return platform_fee, restaurant_payout, driver_payout