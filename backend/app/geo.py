from decimal import Decimal, ROUND_HALF_UP
import math

def calculate_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcula a distância em quilômetros entre dois pontos geográficos."""
    R = 6371.0  # Raio médio da Terra em km

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return round(R * c, 2)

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