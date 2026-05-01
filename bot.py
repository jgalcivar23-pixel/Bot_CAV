import os
import json
import re
import requests
import pytz
from datetime import datetime
from groq import Groq
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# ============================================
# 1. CONFIGURACIÓN
# ============================================

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

client = Groq(api_key=GROQ_API_KEY)

ECUADOR_TZ = pytz.timezone("America/Guayaquil")
MEMORIA_PATH = "memoria.json"

# Estado por usuario (Telegram chat_id)
estados = {}

# ============================================
# 2. UTILIDADES TIEMPO
# ============================================

def hora_ecuador():
    ahora = datetime.now(ECUADOR_TZ)
    return {
        "fecha": ahora.strftime("%d/%m/%Y"),
        "hora": ahora.strftime("%I:%M %p")
    }

# ============================================
# 3. MEMORIA
# ============================================

def cargar_memoria():
    if os.path.exists(MEMORIA_PATH):
        with open(MEMORIA_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def guardar_memoria(memoria):
    with open(MEMORIA_PATH, "w", encoding="utf-8") as f:
        json.dump(memoria, f, ensure_ascii=False, indent=2)

def obtener_perfil(nombre):
    memoria = cargar_memoria()
    return memoria.get(nombre.lower())

def actualizar_perfil(nombre, datos):
    memoria = cargar_memoria()
    clave = nombre.lower()

    if clave not in memoria:
        memoria[clave] = {"perfil": {}, "historial": []}

    memoria[clave]["perfil"].update(datos)
    guardar_memoria(memoria)

def guardar_interaccion(nombre, rol, contenido):
    memoria = cargar_memoria()
    clave = nombre.lower()

    if clave not in memoria:
        memoria[clave] = {"perfil": {}, "historial": []}

    memoria[clave]["historial"].append({
        "fecha": hora_ecuador()["fecha"],
        "hora": hora_ecuador()["hora"],
        "rol": rol,
        "contenido": contenido
    })

    guardar_memoria(memoria)

# ============================================
# 4. DETECTAR NOMBRE Y COORDENADAS
# ============================================

def extraer_nombre(texto):
    texto = texto.lower()
    frases = ["hola soy", "me llamo", "soy", "mi nombre es"]
    for f in frases:
        if texto.startswith(f):
            return texto.replace(f, "").strip().title()
    return texto.title()

def parsear_coordenadas(texto):
    patron = r'(-?\d+\.?\d*)[,\s]+(-?\d+\.?\d*)'
    m = re.findall(patron, texto)
    if m:
        lat, lon = float(m[0][0]), float(m[0][1])
        if -5 <= lat <= 2 and -82 <= lon <= -75:
            return lat, lon
    return None, None

# ============================================
# 5. CLIMA
# ============================================

def obtener_clima(lat, lon):
    try:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "current": [
                "temperature_2m",
                "relative_humidity_2m",
                "precipitation",
                "wind_speed_10m",
                "surface_pressure",
                "apparent_temperature"
            ],
            "daily": [
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_sum"
            ],
            "timezone": "America/Guayaquil",
            "forecast_days": 1
        }

        r = requests.get(url, params=params, timeout=10)
        d = r.json()

        return {
            "temp": d["current"]["temperature_2m"],
            "humedad": d["current"]["relative_humidity_2m"],
            "precipitacion": d["current"]["precipitation"],
            "viento": d["current"]["wind_speed_10m"],
            "presion": d["current"]["surface_pressure"],
            "sensacion": d["current"]["apparent_temperature"],
            "tmax": d["daily"]["temperature_2m_max"][0],
            "tmin": d["daily"]["temperature_2m_min"][0],
            "lluvia_dia": d["daily"]["precipitation_sum"][0],
        }

    except:
        return None

# ============================================
# 6. PROMPT CAVI
# ============================================

def prompt_cavi(nombre):
    return f"""
Eres CAVI, asistente agronómica de cacao.
Actúas como técnica de campo experta en Monilia y Phytophthora.

Usuario actual: {nombre}

Responde técnico, claro y con criterio agronómico.
Máximo 4 párrafos.
"""

# ============================================
# 7. RESPUESTA IA
# ============================================

def responder_ia(nombre, mensaje):
    resp = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": prompt_cavi(nombre)},
            {"role": "user", "content": mensaje}
        ],
        temperature=0.7,
        max_tokens=800
    )
    return resp.choices[0].message.content

# ============================================
# 8. MENSAJES TELEGRAM
# ============================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🌿 CAVI activa.\nEscribe tu nombre para comenzar."
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    texto = update.message.text

    estado = estados.get(chat_id, {
        "fase": "nombre",
        "nombre": None,
        "lat": None,
        "lon": None
    })

    # -------------------------
    # FASE NOMBRE
    # -------------------------
    if estado["fase"] == "nombre":
        nombre = extraer_nombre(texto)
        estado["nombre"] = nombre
        estado["fase"] = "ubicacion"
        estados[chat_id] = estado

        await update.message.reply_text(
            f"Hola {nombre} 🌿\nEnvíame tu ubicación con coordenadas."
        )
        return

    # -------------------------
    # FASE UBICACIÓN
    # -------------------------
    if estado["fase"] == "ubicacion":
        lat, lon = parsear_coordenadas(texto)

        if lat and lon:
            estado["lat"] = lat
            estado["lon"] = lon
            estado["fase"] = "libre"
            estados[chat_id] = estado

            clima = obtener_clima(lat, lon)

            if clima:
                msg = f"""
🌿 Datos registrados

🌡 Temp: {clima['temp']}°C
💧 Humedad: {clima['humedad']}%
🌧 Lluvia: {clima['lluvia_dia']} mm

Ahora puedes consultarme sobre tu cultivo.
"""
                await update.message.reply_text(msg)
                return

        await update.message.reply_text(
            "No entendí las coordenadas. Ejemplo: -2.31, -80.88"
        )
        return

    # -------------------------
    # FASE LIBRE
    # -------------------------
    nombre = estado.get("nombre", "Agricultor")

    respuesta = responder_ia(nombre, texto)

    guardar_interaccion(nombre, "user", texto)
    guardar_interaccion(nombre, "cavi", respuesta)

    await update.message.reply_text(respuesta)

# ============================================
# 9. MAIN
# ============================================

app = Application.builder().token(TELEGRAM_TOKEN).build()

app.add_handler(CommandHandler("start", start))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

app.run_polling()
