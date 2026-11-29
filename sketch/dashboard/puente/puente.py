import argparse
import json
import math
import os
import random
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

CARPETA = os.path.dirname(os.path.abspath(__file__))
CARPETA_WEB = os.path.join(CARPETA, "..", "web")
ARCHIVO_SECRETOS = os.path.join(CARPETA, "secretos.json")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS telemetria (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    estado    TEXT,
    juego     TEXT,
    joy_x     INTEGER,
    joy_y     INTEGER,
    direccion TEXT,
    boton     INTEGER,
    puntaje   INTEGER,
    vidas     INTEGER,
    nivel     INTEGER,
    led_modo  TEXT,
    led_r     INTEGER,
    led_g     INTEGER,
    led_b     INTEGER
);
CREATE TABLE IF NOT EXISTS eventos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    juego     TEXT,
    evento    TEXT,
    puntaje   INTEGER,
    nivel     INTEGER,
    vidas     INTEGER,
    detalle   TEXT
);
CREATE TABLE IF NOT EXISTS comandos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    comando   TEXT,
    respuesta TEXT
);
CREATE INDEX IF NOT EXISTS idx_tel_ts ON telemetria(ts);
CREATE INDEX IF NOT EXISTS idx_ev_ts ON eventos(ts);
"""

class BaseDatos:

    def __init__(self, ruta):
        self.con = sqlite3.connect(ruta, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        self.lock = threading.Lock()

    def ejecutar(self, sql, params=()):
        with self.lock:
            cur = self.con.execute(sql, params)
            self.con.commit()
            return cur.lastrowid

    def consultar(self, sql, params=()):
        with self.lock:
            return [dict(f) for f in self.con.execute(sql, params).fetchall()]

def ahora():
    return datetime.now().isoformat(sep=" ", timespec="milliseconds")

def ahora_con_zona():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")

class Nube:

    MAX_COLA = 5000

    def __init__(self, url, clave):
        self.base = url.rstrip("/") + "/rest/v1"
        self.clave = clave
        self.colas = {"telemetria": [], "eventos": []}
        self.lock = threading.Lock()
        self.ok = False
        self.error = None
        self.esperando_ack = {}

    def pedir(self, metodo, ruta, cuerpo=None):
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        encabezados = {"apikey": self.clave, "Content-Type": "application/json", "Prefer": "return=minimal"}
        if self.clave.startswith("eyJ"):
            encabezados["Authorization"] = "Bearer " + self.clave
        req = urllib.request.Request(self.base + ruta, data=datos, method=metodo, headers=encabezados)
        with urllib.request.urlopen(req, timeout=10) as r:
            texto = r.read()
            return json.loads(texto) if texto else None

    def encolar(self, tabla, fila):
        with self.lock:
            cola = self.colas[tabla]
            cola.append(fila)
            del cola[:-self.MAX_COLA]

    def pendientes(self):
        with self.lock:
            return sum(len(c) for c in self.colas.values())

    def hilo_subida(self):
        while True:
            time.sleep(2)
            for tabla in self.colas:
                with self.lock:
                    lote, self.colas[tabla] = self.colas[tabla][:500], self.colas[tabla][500:]
                if not lote:
                    continue
                try:
                    self.pedir("POST", "/" + tabla, lote)
                    self.ok, self.error = True, None
                except Exception as e:
                    with self.lock:
                        self.colas[tabla][:0] = lote
                        del self.colas[tabla][:-self.MAX_COLA]
                    self.ok, self.error = False, str(e)
                    print(f"[nube] no se pudo subir {tabla}: {e}")

    def hilo_comandos(self, db, estado):
        while True:
            time.sleep(1)
            with estado.lock:
                enviar = estado.enviar
            if enviar is None:
                continue
            try:
                lista = self.pedir("GET", "/comandos?estado=eq.pendiente&order=id.asc&select=id,comando") or []
                for c in lista:
                    comando = c["comando"].strip().upper()
                    db.ejecutar("INSERT INTO comandos (ts, comando) VALUES (?,?)", (ahora(), comando))
                    enviar(comando)
                    self.esperando_ack[comando] = c["id"]
                    self.pedir("PATCH", f"/comandos?id=eq.{c['id']}", {"estado": "enviado"})
                    print(f"[nube] comando del dashboard web: {comando}")
            except Exception as e:
                self.ok, self.error = False, str(e)

    def confirmar(self, comando, ok):
        id_nube = self.esperando_ack.pop(comando, None)
        if id_nube is None:
            return

        def tarea():
            try:
                self.pedir("PATCH", f"/comandos?id=eq.{id_nube}",
                           {"estado": "ok" if ok else "error", "respuesta": "ack del ESP32"})
            except Exception as e:
                print(f"[nube] no se pudo confirmar el comando: {e}")
        threading.Thread(target=tarea, daemon=True).start()

class Estado:

    def __init__(self):
        self.ultima = None
        self.ultimo_dato = 0.0
        self.conectado = False
        self.puerto = None
        self.lock = threading.Lock()
        self.enviar = None
        self.nube = None

def guardar_linea(linea, db, estado):
    linea = linea.strip()
    if not linea.startswith("{"):
        return
    try:
        dato = json.loads(linea)
    except json.JSONDecodeError:
        return

    ts = ahora()
    with estado.lock:
        estado.ultimo_dato = time.time()

    tipo = dato.get("tipo")
    if tipo == "telemetria":
        led = dato.get("led", [0, 0, 0])
        db.ejecutar(
            "INSERT INTO telemetria (ts, estado, juego, joy_x, joy_y, direccion, boton,"
            " puntaje, vidas, nivel, led_modo, led_r, led_g, led_b)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, dato.get("estado"), dato.get("juego"), dato.get("joy_x"), dato.get("joy_y"),
             dato.get("direccion"), dato.get("boton"), dato.get("puntaje"), dato.get("vidas"),
             dato.get("nivel"), dato.get("led_modo"), led[0], led[1], led[2]),
        )
        dato["ts"] = ts
        with estado.lock:
            estado.ultima = dato
        if estado.nube:
            estado.nube.encolar("telemetria", {
                "ts": ahora_con_zona(), "estado": dato.get("estado"), "juego": dato.get("juego"),
                "joy_x": dato.get("joy_x"), "joy_y": dato.get("joy_y"), "direccion": dato.get("direccion"),
                "boton": dato.get("boton"), "puntaje": dato.get("puntaje"), "vidas": dato.get("vidas"),
                "nivel": dato.get("nivel"), "led_modo": dato.get("led_modo"),
                "led_r": led[0], "led_g": led[1], "led_b": led[2]})

    elif tipo == "ack":
        db.ejecutar(
            "UPDATE comandos SET respuesta = ? WHERE id = (SELECT MAX(id) FROM comandos WHERE comando = ?)",
            ("ok" if dato.get("ok") else "error", dato.get("comando", "")),
        )
        if estado.nube:
            estado.nube.confirmar(dato.get("comando", ""), bool(dato.get("ok")))

    elif "evento" in dato:
        db.ejecutar(
            "INSERT INTO eventos (ts, juego, evento, puntaje, nivel, vidas, detalle)"
            " VALUES (?,?,?,?,?,?,?)",
            (ts, dato.get("juego"), dato.get("evento"), dato.get("puntaje"),
             dato.get("nivel"), dato.get("vidas"), json.dumps(dato)),
        )
        if estado.nube:
            estado.nube.encolar("eventos", {
                "ts": ahora_con_zona(), "juego": dato.get("juego"), "evento": dato.get("evento"),
                "puntaje": dato.get("puntaje"), "nivel": dato.get("nivel"), "vidas": dato.get("vidas"),
                "detalle": dato})

def hilo_serial(puerto, baudios, db, estado):
    import serial

    while True:
        try:
            with serial.Serial(puerto, baudios, timeout=1) as ser:
                print(f"[serial] conectado a {puerto}")
                with estado.lock:
                    estado.conectado = True
                    estado.puerto = puerto
                    estado.enviar = lambda texto: ser.write((texto + "\n").encode())
                while True:
                    crudo = ser.readline()
                    if crudo:
                        guardar_linea(crudo.decode("utf-8", errors="replace"), db, estado)
        except Exception as error:
            with estado.lock:
                estado.conectado = False
                estado.enviar = None
            print(f"[serial] sin conexion ({error}); reintento en 3 s")
            time.sleep(3)

def hilo_simulador(db, estado):
    print("[simulador] generando datos de prueba (sin placa)")
    pendientes = []
    led = {"modo": "auto", "rgb": [0, 40, 40]}

    def recibir(texto):
        pendientes.append(texto.strip().upper())

    with estado.lock:
        estado.conectado = True
        estado.puerto = "SIMULADOR"
        estado.enviar = recibir

    rnd = random.Random()
    t0 = time.time()
    juego, puntaje, vidas, nivel = "menu", 0, 0, 0
    proximo_cambio = time.time() + 5
    guardar_linea('{"tipo":"evento","juego":"sistema","evento":"arranque","puntaje":0,"nivel":0,"vidas":0}', db, estado)

    while True:
        while pendientes:
            cmd = pendientes.pop(0)
            if cmd == "LED AUTO":
                led["modo"] = "auto"
            elif cmd == "LED OFF":
                led = {"modo": "apagado", "rgb": [0, 0, 0]}
            elif cmd.startswith("LED "):
                try:
                    led = {"modo": "manual", "rgb": [int(v) for v in cmd.split()[1:4]]}
                except ValueError:
                    pass
            elif cmd == "MENU":
                juego = "menu"
                puntaje, vidas, nivel = 0, 0, 0
            guardar_linea(json.dumps({"tipo": "ack", "comando": cmd, "ok": True}), db, estado)

        if time.time() > proximo_cambio:
            if juego == "menu":
                juego = rnd.choice(["donkeykong", "pacman"])
                puntaje, vidas, nivel = 0, 3, 1
                guardar_linea(json.dumps({"tipo": "evento", "juego": juego, "evento": "inicio",
                                          "puntaje": 0, "nivel": 1, "vidas": 3}), db, estado)
                proximo_cambio = time.time() + rnd.uniform(15, 30)
            else:
                guardar_linea(json.dumps({"tipo": "evento", "juego": juego,
                                          "evento": rnd.choice(["game_over", "game_over", "victoria"]),
                                          "puntaje": puntaje, "nivel": nivel, "vidas": vidas}), db, estado)
                juego = "menu"
                puntaje, vidas, nivel = 0, 0, 0
                proximo_cambio = time.time() + 5

        if juego != "menu":
            puntaje += rnd.choice([0, 10, 10, 50, 100])
            if rnd.random() < 0.01 and vidas > 1:
                vidas -= 1

        t = time.time() - t0
        x = int(2048 + 1900 * math.sin(t / 1.7) * (juego != "menu"))
        y = int(2048 + 1900 * math.cos(t / 2.3) * (juego != "menu"))
        if led["modo"] == "auto":
            led["rgb"] = {"menu": [0, 40, 40], "donkeykong": [40, 0, 0], "pacman": [40, 40, 0]}[juego]
        dato = {"tipo": "telemetria", "estado": juego, "juego": juego if juego != "menu" else "ninguno",
                "joy_x": max(0, min(4095, x)), "joy_y": max(0, min(4095, y)), "direccion": "centro",
                "boton": int(rnd.random() < 0.1), "puntaje": puntaje, "vidas": vidas, "nivel": nivel,
                "led_modo": led["modo"], "led": led["rgb"], "uptime": int(t)}
        guardar_linea(json.dumps(dato), db, estado)
        time.sleep(0.5)

def crear_manejador(db, estado):
    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def responder(self, cuerpo, tipo="application/json", codigo=200):
            datos = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(datos)

        def archivo(self, nombre, tipo):
            with open(os.path.join(CARPETA_WEB, nombre), "rb") as f:
                self.responder(f.read(), tipo)

        def do_GET(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)

            if url.path in ("/", "/index.html"):
                return self.archivo("index.html", "text/html; charset=utf-8")
            if url.path in ("/chart.umd.min.js", "/config.js"):
                return self.archivo(url.path[1:], "application/javascript")
            if url.path == "/styles.css":
                return self.archivo("styles.css", "text/css; charset=utf-8")

            if url.path == "/api/estado":
                with estado.lock:
                    return self.responder({
                        "conectado": estado.conectado,
                        "puerto": estado.puerto,
                        "recibiendo": time.time() - estado.ultimo_dato < 3,
                        "ultima": estado.ultima,
                        "nube": None if not estado.nube else {
                            "ok": estado.nube.ok, "error": estado.nube.error,
                            "pendientes": estado.nube.pendientes()},
                    })

            if url.path == "/api/telemetria":
                minutos = float(q.get("minutos", ["5"])[0])
                desde = datetime.fromtimestamp(time.time() - minutos * 60).isoformat(sep=" ")
                filas = db.consultar(
                    "SELECT ts, joy_x, joy_y, puntaje, estado FROM telemetria WHERE ts >= ? ORDER BY ts", (desde,))
                return self.responder(filas)

            if url.path == "/api/eventos":
                limite = int(q.get("limite", ["30"])[0])
                return self.responder(db.consultar(
                    "SELECT ts, juego, evento, puntaje, nivel, vidas FROM eventos ORDER BY id DESC LIMIT ?", (limite,)))

            if url.path == "/api/partidas":
                return self.responder(db.consultar(
                    "SELECT ts, juego, evento, puntaje, nivel FROM eventos"
                    " WHERE evento IN ('game_over','victoria') AND juego IN ('donkeykong','pacman')"
                    " ORDER BY id DESC LIMIT 20")[::-1])

            if url.path == "/api/resumen":
                fila = db.consultar(
                    "SELECT"
                    " SUM(evento='inicio' AND juego='donkeykong') AS partidas_dk,"
                    " SUM(evento='inicio' AND juego='pacman') AS partidas_pm,"
                    " MAX(CASE WHEN juego='donkeykong' AND evento IN ('game_over','victoria') THEN puntaje END) AS record_dk,"
                    " MAX(CASE WHEN juego='pacman' AND evento IN ('game_over','victoria') THEN puntaje END) AS record_pm,"
                    " SUM(evento='victoria') AS victorias"
                    " FROM eventos")[0]
                fila["lecturas"] = db.consultar("SELECT COUNT(*) AS n FROM telemetria")[0]["n"]
                return self.responder(fila)

            self.responder({"error": "no encontrado"}, codigo=404)

        def do_POST(self):
            if urlparse(self.path).path != "/api/comando":
                return self.responder({"error": "no encontrado"}, codigo=404)
            largo = int(self.headers.get("Content-Length", 0))
            try:
                comando = json.loads(self.rfile.read(largo) or b"{}").get("comando", "").strip()
            except json.JSONDecodeError:
                comando = ""
            if not comando or len(comando) > 40:
                return self.responder({"ok": False, "error": "comando invalido"}, codigo=400)
            with estado.lock:
                enviar = estado.enviar
            if enviar is None:
                return self.responder({"ok": False, "error": "arcade desconectado"}, codigo=503)
            db.ejecutar("INSERT INTO comandos (ts, comando) VALUES (?,?)", (ahora(), comando.upper()))
            enviar(comando)
            self.responder({"ok": True, "comando": comando})

    return Manejador

def main():
    p = argparse.ArgumentParser(description="Puente Serial -> SQLite -> Dashboard del Mini Arcade")
    p.add_argument("--puerto", help="puerto serie del ESP32 (ej: COM5 o /dev/ttyUSB0)")
    p.add_argument("--baudios", type=int, default=115200)
    p.add_argument("--db", default=os.path.join(CARPETA, "arcade.db"))
    p.add_argument("--secretos", default=ARCHIVO_SECRETOS, help="archivo con la URL y la clave de Supabase")
    p.add_argument("--http", type=int, default=8000, help="puerto del dashboard web")
    p.add_argument("--simular", action="store_true", help="usar datos de prueba sin placa")
    args = p.parse_args()

    if not args.puerto and not args.simular:
        p.error("indicar --puerto COMx o usar --simular")

    db = BaseDatos(args.db)
    estado = Estado()

    if os.path.exists(args.secretos):
        with open(args.secretos, encoding="utf-8") as f:
            secretos = json.load(f)
        estado.nube = Nube(secretos["supabase_url"], secretos["service_role_key"])
        threading.Thread(target=estado.nube.hilo_subida, daemon=True).start()
        threading.Thread(target=estado.nube.hilo_comandos, args=(db, estado), daemon=True).start()
        print(f"[nube] subiendo datos a {secretos['supabase_url']}")
    else:
        print("[nube] sin secretos.json: solo base local y dashboard local")

    if args.simular:
        threading.Thread(target=hilo_simulador, args=(db, estado), daemon=True).start()
    else:
        threading.Thread(target=hilo_serial, args=(args.puerto, args.baudios, db, estado), daemon=True).start()

    servidor = ThreadingHTTPServer(("0.0.0.0", args.http), crear_manejador(db, estado))
    print(f"[web] dashboard en http://localhost:{args.http}  (Ctrl+C para salir)")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nchau!")

if __name__ == "__main__":
    main()
