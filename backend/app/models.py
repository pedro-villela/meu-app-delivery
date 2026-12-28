from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import relationship
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    phone = Column(String, nullable=False)
    role = Column(String, default="customer", nullable=False)  # customer, restaurant_owner, admin

    restaurants = relationship("Restaurant", back_populates="owner")
    orders = relationship("Order", back_populates="customer")


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(Integer, primary_key=True, index=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    address = Column(String, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    delivery_radius_km = Column(Float, default=5.0, nullable=False)
    delivery_fee = Column(Numeric(10, 2), default=0.00, nullable=False)
    logistics_type = Column(String, default="MARKETPLACE", nullable=False)
    is_open = Column(Boolean, default=True, nullable=False)

    owner = relationship("User", back_populates="restaurants")
    products = relationship("Product", back_populates="restaurant")
    orders = relationship("Order", back_populates="restaurant")


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    price = Column(Numeric(10, 2), nullable=False)
    is_available = Column(Boolean, default=True, nullable=False)

    restaurant = relationship("Restaurant", back_populates="products")


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    customer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id"), nullable=False)
    status = Column(String, default="awaiting_acceptance", nullable=False)
    items_total = Column(Numeric(10, 2), nullable=False)
    delivery_fee = Column(Numeric(10, 2), nullable=False)
    grand_total = Column(Numeric(10, 2), nullable=False)
    delivery_address = Column(String, nullable=False)
    delivery_lat = Column(Float, nullable=False)
    delivery_lng = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    payment_status = Column(String, default="held", nullable=False)  # "held" = valor retido
    idempotency_key = Column(String, unique=True, index=True, nullable=True)
    logistics_type = Column(String, default="MARKETPLACE", nullable=False)  # "MARKETPLACE" | "FULL"
    sla_expires_at = Column(DateTime, nullable=True)       # prazo limite para o restaurante aceitar
    prep_time_minutes = Column(Integer, nullable=True)     # preenchido quando o restaurante aceita
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    dispatch_at = Column(DateTime(timezone=True), nullable=True)
    dispatch_triggered = Column(Boolean, default=False)
    delivery_pin = Column(String(4), nullable=True)         # PIN de 4 dígitos gerado no despacho
    pin_attempts = Column(Integer, default=0, nullable=False) # contador contra força bruta
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    platform_fee = Column(Numeric(10, 2), nullable=True)     # Comissão retida pela plataforma
    restaurant_payout = Column(Numeric(10, 2), nullable=True) # Repasse líquido do restaurante
    driver_payout = Column(Numeric(10, 2), nullable=True)     # Repasse líquido do entregador

    customer = relationship("User", back_populates="orders")
    restaurant = relationship("Restaurant", back_populates="orders")
    items = relationship("OrderItem", back_populates="order")


class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_price = Column(Numeric(10, 2), nullable=False)

    order = relationship("Order", back_populates="items")
    product = relationship("Product")

class OrderEvent(Base):
    __tablename__ = "order_events"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    event_type = Column(String, nullable=False)  # ex: "sla_expired"
    description = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)