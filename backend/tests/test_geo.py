from decimal import Decimal, ROUND_HALF_UP

from app.geo import calculate_distance_km


def test_mesmo_ponto_retorna_zero():
    # Arrange & Act
    distancia = calculate_distance_km(-21.1775, -47.8103, -21.1775, -47.8103)

    # Assert
    assert distancia == 0.0


def test_pontos_proximos_dentro_do_raio():
    # Coordenadas de dois pontos muito próximos
    distancia = calculate_distance_km(-21.1775, -47.8103, -21.1780, -47.8110)

    assert distancia > 0
    assert distancia < 1.0  # Menos de 1 km


def test_pontos_distantes_fora_do_raio():
    # Dois pontos bem afastados
    distancia = calculate_distance_km(-21.1775, -47.8103, -21.2500, -47.9000)

    assert distancia > 5.0


DRIVER_BASE_FEE = Decimal("5.00")
DRIVER_RATE_PER_KM = Decimal("2.00")

def calculate_full_delivery_fee(distance_km: float) -> Decimal:
    """
    Calcula a taxa de entrega para o modelo FULL com base na distância.
    Estruturado aqui para facilitar futura troca do Haversine por OSRM/Google Maps.
    """
    quant = Decimal("0.01")
    dist = Decimal(str(round(distance_km, 2)))
    return (DRIVER_BASE_FEE + (dist * DRIVER_RATE_PER_KM)).quantize(quant, rounding=ROUND_HALF_UP)