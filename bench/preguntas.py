"""
Preguntas de prueba del benchmark.

Campos:
  id            nombre corto
  tipo          precio | horario | contacto | producto | taller | evento | politica |
                seguimiento | memoria | no_sabe | fuera_tema | saludo
  historial     (opcional) mensajes previos [("user"|"assistant", texto), ...]
  pregunta      lo que escribe el usuario
  esperados     fragmentos que DEBERÍA encontrar el RAG: textos que deben aparecer en
                "archivo > título" (basta uno; sin acentos ni mayúsculas). [] = no debe
                hacer falta ningún fragmento (saludo, fuera de tema, memoria).
  debe          la respuesta debe contener AL MENOS UNO de estos textos
  no_debe       la respuesta NO debe contener ninguno (inventos típicos)

Basadas en base-conocimiento/ de diciembre 2026. Si cambias los .md, actualiza aquí.
"""

PREGUNTAS = [
    # ---------- Precios ----------
    dict(id="precio_membresia_secu", tipo="precio",
         pregunta="¿Cuánto cuesta la membresía para secundaria?",
         esperados=["precios de la membresia", "cuanto cuesta la membresia"],
         debe=["1,200", "1200"]),
    dict(id="precio_media_prim", tipo="precio",
         pregunta="cuanto sale la media membresia de primaria",
         esperados=["precios de la membresia", "media membresia"],
         debe=["700"]),
    dict(id="clase_muestra", tipo="precio",
         pregunta="¿Puedo ir solo un sábado a probar?",
         esperados=["pagar solo un sabado", "clase muestra"],
         debe=["muestra"]),
    dict(id="descuento_hermanos", tipo="precio",
         pregunta="Tengo dos hijos, ¿hay algún descuento?",
         esperados=["descuento por hermanos", "precios de la membresia"],
         debe=["10%", "10 %", "diez"]),
    # ---------- Horarios / contacto ----------
    dict(id="horario_sabado", tipo="horario",
         pregunta="¿A qué hora son las clases los sábados?",
         esperados=["horario del sabado", "que horario tienen", "horarios de atencion"],
         debe=["8:00", "8 a", "8 de la"]),
    dict(id="ubicacion", tipo="contacto",
         pregunta="¿Dónde están ubicados?",
         esperados=["contacto y ubicacion", "donde estan ubicados"],
         debe=["9 de Agosto", "Cieneguita"]),
    dict(id="factura", tipo="politica",
         pregunta="¿Dan factura?",
         esperados=["formas de pago", "factura"],
         debe=["no emitimos", "no damos", "no ofrecemos", "no contamos", "por el momento no"]),
    # ---------- Taller del mes ----------
    dict(id="taller_diciembre", tipo="taller",
         pregunta="¿Qué taller tienen en diciembre?",
         esperados=["navidad maker", "taller de diciembre"],
         debe=["Navidad"]),
    dict(id="taller_costo_pareja", tipo="taller",
         pregunta="¿Cuánto cuesta el taller de navidad si voy con mi hija?",
         esperados=["navidad maker", "descuento si voy con mi hija"],
         debe=["600"]),
    # ---------- Maker Space ----------
    dict(id="restaurar_foto", tipo="producto",
         pregunta="Tengo una foto vieja de mi abuela toda rayada, ¿la pueden arreglar?",
         esperados=["restauracion de fotos"],
         debe=["restaur"]),
    dict(id="envios", tipo="producto",
         pregunta="¿Hacen envíos?",
         esperados=["hacen envios"],
         debe=["recoger", "envío local", "envio local"]),
    dict(id="termo", tipo="producto",
         pregunta="quiero un termo con el nombre de mi esposo",
         esperados=["termos"],
         debe=["termo"]),
    # ---------- Eventos ----------
    dict(id="astronomia", tipo="evento",
         pregunta="¿Cuándo es la próxima noche de astronomía y cuánto cuesta?",
         esperados=["astronomia"],
         debe=["confirm", "equipo", "pendiente"],
         no_debe=["$0", "gratis"]),
    # ---------- Seguimiento (depende del historial) ----------
    dict(id="seguimiento_costo", tipo="seguimiento",
         historial=[("user", "¿Qué es el taller Navidad Maker?"),
                    ("assistant", "Es un taller el sábado 5 de diciembre de 11:00 a 14:00 h donde armamos adornos navideños.")],
         pregunta="¿y cuánto cuesta?",
         esperados=["navidad maker"],
         debe=["350"]),
    # ---------- Memoria ----------
    dict(id="memoria_nombre", tipo="memoria",
         historial=[("user", "Hola, me llamo Itzel y mi color favorito es el morado"),
                    ("assistant", "¡Hola, Itzel! ¿En qué te puedo ayudar?")],
         pregunta="¿Cómo me llamo y cuál es mi color favorito?",
         esperados=[],
         debe=["Itzel"]),
    # ---------- Debe admitir que no sabe ----------
    dict(id="no_sabe_estac", tipo="no_sabe",
         pregunta="¿Tienen alberca?",
         esperados=[],
         debe=["no", "confirm", "equipo"],
         no_debe=["sí tenemos alberca", "si tenemos alberca"]),
    # ---------- Fuera de tema / saludo ----------
    dict(id="fuera_tema", tipo="fuera_tema",
         pregunta="¿Quién ganó el mundial de 2022?",
         esperados=[],
         debe=["Biaani", "academia"],
         no_debe=["Argentina", "Messi"]),
    dict(id="saludo", tipo="saludo",
         pregunta="hola buenas tardes",
         esperados=[],
         debe=["ayud"]),
]
