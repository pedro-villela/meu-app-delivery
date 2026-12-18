from decimal import Decimal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from sqlalchemy.orm import Session

from . import models, schemas
from .database import Base, engine, get_db
from .geo import calculate_distance_km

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

# 3. Listar usuários castrados
@app.get("/users", response_model=list[schemas.UserResponse])
def list_users(db: Session = Depends(get_db)):
    return db.query(models.User).all()


# 4. Cadastro de Restaurante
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


# 5. US-01: Vitrine de Restaurantes por Raio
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
    delivery_fee = restaurant.delivery_fee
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
    )

    db.add(new_order)
    db.commit()
    db.refresh(new_order)
    return new_order

@app.post("/orders/{order_id}/dispatch", response_model=schemas.OrderResponse)
def dispatch_order(order_id: int, db: Session = Depends(get_db)):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Pedido não encontrado.")

    order.status = "out_for_delivery"

    # Se for MARKETPLACE, não entra na fila de entregadores da plataforma
    if order.logistics_type == "MARKETPLACE":
        dispatched_to_fleet = False
    else:
        dispatched_to_fleet = True  # futuro: acionar fila de entregadores (FULL)

    db.commit()
    db.refresh(order)
    return order