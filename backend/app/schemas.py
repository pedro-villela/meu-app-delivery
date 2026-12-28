from decimal import Decimal
from datetime import datetime
from pydantic import BaseModel


# --- Usuários ---
class UserCreate(BaseModel):
    name: str
    email: str
    password: str
    phone: str
    role: str = "customer"  # customer ou restaurant_owner


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    phone: str
    role: str

    class Config:
        from_attributes = True


# --- Restaurantes ---
class RestaurantCreate(BaseModel):
    owner_id: int
    name: str
    address: str
    latitude: float
    longitude: float
    logistics_type: str = "MARKETPLACE"
    delivery_radius_km: float = 5.0
    delivery_fee: Decimal = Decimal("5.00")


class RestaurantResponse(BaseModel):
    id: int
    name: str
    address: str
    latitude: float
    longitude: float
    logistics_type: str = "MARKETPLACE"
    delivery_radius_km: float
    delivery_fee: Decimal
    is_open: bool
    distance_km: float | None = None

    class Config:
        from_attributes = True

# --- Produtos (Cardápio) ---
class ProductCreate(BaseModel):
    name: str
    description: str | None = None
    price: Decimal
    is_available: bool = True


class ProductResponse(BaseModel):
    id: int
    restaurant_id: int
    name: str
    description: str | None
    price: Decimal
    is_available: bool

    class Config:
        from_attributes = True


# --- Pedidos (US-02 e US-07) ---
class OrderItemCreate(BaseModel):
    product_id: int
    quantity: int


class OrderCreate(BaseModel):
    customer_id: int
    restaurant_id: int
    delivery_address: str
    delivery_lat: float
    delivery_lng: float
    items: list[OrderItemCreate]


class OrderItemResponse(BaseModel):
    product_id: int
    quantity: int
    unit_price: Decimal

    class Config:
        from_attributes = True


class OrderResponse(BaseModel):
    id: int
    customer_id: int
    restaurant_id: int
    status: str
    payment_status: str
    items_total: Decimal
    delivery_fee: Decimal
    grand_total: Decimal
    delivery_address: str
    logistics_type: str = "MARKETPLACE"
    items: list[OrderItemResponse]
    delivery_pin: str | None = None #em projetos maiores, é melhor criar schema separado
    delivered_at: datetime | None = None #idem
    sla_expires_at: datetime | None = None
    prep_time_minutes: int | None = None
    accepted_at: datetime | None = None
    dispatch_at: datetime | None = None
    platform_fee: Decimal | None = None
    restaurant_payout: Decimal | None = None #comissao restaurante
    driver_payout: Decimal | None = None #comissao do entregador
    dispatch_triggered: bool = False

    class Config:
        from_attributes = True

class OrderAccept(BaseModel):
    prep_time_minutes: int = 30 #tempo padrao de preparo

    class Config:
        from_attributes = True

class OrderEventResponse(BaseModel):
    id: int
    order_id: int
    event_type: str
    description: str
    created_at: datetime

    class Config:
        from_attributes = True

class OrderDeliverRequest(BaseModel):
    pin: str
    driver_lat: float
    driver_lng: float