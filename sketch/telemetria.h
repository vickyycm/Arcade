#pragma once

#define LED_RGB_PIN 48
const unsigned long INTERVALO_TELEMETRIA = 500;
const uint8_t BRILLO_LED = 40;

void volverAlMenu();

enum ModoLed { LED_AUTO, LED_MANUAL, LED_APAGADO };
ModoLed modoLed = LED_AUTO;
uint8_t ledManualR = 0, ledManualG = 0, ledManualB = 0;
uint8_t ledActualR = 255, ledActualG = 255, ledActualB = 255;
unsigned long ultimaTelemetria = 0;

char bufferComando[48];
uint8_t largoComando = 0;

const char *nombreEstado(EstadoSistema e) {
  switch (e) {
    case MENU_PRINCIPAL:     return "menu";
    case JUEGO_DONKEY_KONG:  return "donkeykong";
    case JUEGO_PACMAN:       return "pacman";
    case PANTALLA_GAME_OVER: return "game_over";
    case PANTALLA_VICTORIA:  return "victoria";
  }
  return "desconocido";
}

const char *juegoActual() {
  if (estadoActual == JUEGO_PACMAN) return "pacman";
  if (estadoActual == MENU_PRINCIPAL) return "ninguno";
  return "donkeykong";
}

const char *direccionJoystick(int x, int y) {
  if (y < UMBRAL_ABAJO) return "arriba";
  if (y > UMBRAL_ARRIBA) return "abajo";
  if (x > UMBRAL_ARRIBA) return "izquierda";
  if (x < UMBRAL_ABAJO) return "derecha";
  return "centro";
}

void datosJuego(unsigned long &puntaje, int &vidas, int &nivel) {
  if (estadoActual == JUEGO_PACMAN) {
    puntaje = partidaPM.puntaje;
    vidas = partidaPM.vidas;
    nivel = partidaPM.nivel + 1;
  } else if (estadoActual == MENU_PRINCIPAL) {
    puntaje = 0; vidas = 0; nivel = 0;
  } else {
    puntaje = dkPuntuacion;
    vidas = vidasMario;
    nivel = (int)dkEtapaActual;
  }
}

void escribirLed(uint8_t r, uint8_t g, uint8_t b) {
  if (r == ledActualR && g == ledActualG && b == ledActualB) return;
  ledActualR = r; ledActualG = g; ledActualB = b;
  neopixelWrite(LED_RGB_PIN, r, g, b);
}

void reportarEvento(const char *juego, const char *evento) {
  unsigned long puntaje; int vidas, nivel;
  datosJuego(puntaje, vidas, nivel);
  Serial.printf(
    "{\"tipo\":\"evento\",\"juego\":\"%s\",\"evento\":\"%s\","
    "\"puntaje\":%lu,\"nivel\":%d,\"vidas\":%d}\n",
    juego, evento, puntaje, nivel, vidas
  );
}

void actualizarLedAuto() {
  bool titila = (millis() / 250) % 2;
  uint8_t b = BRILLO_LED;

  if (botonEstable) { escribirLed(b, b, b); return; }

  switch (estadoActual) {
    case MENU_PRINCIPAL:     escribirLed(0, b, b); break;
    case JUEGO_DONKEY_KONG:  escribirLed(b, 0, 0); break;
    case JUEGO_PACMAN:       escribirLed(b, b, 0); break;
    case PANTALLA_GAME_OVER: titila ? escribirLed(b, 0, 0) : escribirLed(0, 0, 0); break;
    case PANTALLA_VICTORIA:  titila ? escribirLed(0, b, 0) : escribirLed(0, 0, 0); break;
  }
}

void actualizarLed() {
  if (modoLed == LED_AUTO) actualizarLedAuto();
  else if (modoLed == LED_MANUAL) escribirLed(ledManualR, ledManualG, ledManualB);
  else escribirLed(0, 0, 0);
}

void enviarTelemetria() {
  int x = leerJoyX();
  int y = leerJoyY();
  unsigned long puntaje; int vidas, nivel;
  datosJuego(puntaje, vidas, nivel);
  const char *modo = modoLed == LED_AUTO ? "auto" : modoLed == LED_MANUAL ? "manual" : "apagado";

  Serial.printf(
    "{\"tipo\":\"telemetria\",\"estado\":\"%s\",\"juego\":\"%s\","
    "\"joy_x\":%d,\"joy_y\":%d,\"direccion\":\"%s\",\"boton\":%d,"
    "\"puntaje\":%lu,\"vidas\":%d,\"nivel\":%d,"
    "\"led_modo\":\"%s\",\"led\":[%d,%d,%d],\"uptime\":%lu}\n",
    nombreEstado(estadoActual), juegoActual(),
    x, y, direccionJoystick(x, y), botonEstable ? 1 : 0,
    puntaje, vidas, nivel,
    modo, ledActualR, ledActualG, ledActualB, millis() / 1000
  );
}

void responderComando(const char *cmd, bool ok) {
  Serial.printf("{\"tipo\":\"ack\",\"comando\":\"%s\",\"ok\":%s}\n", cmd, ok ? "true" : "false");
}

void procesarComando(char *cmd) {

  for (char *p = cmd; *p; p++) *p = toupper(*p);

  int r, g, b;
  if (strcmp(cmd, "LED AUTO") == 0) {
    modoLed = LED_AUTO;
    responderComando(cmd, true);
  } else if (strcmp(cmd, "LED OFF") == 0) {
    modoLed = LED_APAGADO;
    responderComando(cmd, true);
  } else if (sscanf(cmd, "LED %d %d %d", &r, &g, &b) == 3) {
    ledManualR = constrain(r, 0, 255);
    ledManualG = constrain(g, 0, 255);
    ledManualB = constrain(b, 0, 255);
    modoLed = LED_MANUAL;
    responderComando(cmd, true);
  } else if (strcmp(cmd, "MENU") == 0) {
    if (estadoActual != MENU_PRINCIPAL) volverAlMenu();
    responderComando(cmd, true);
  } else if (strcmp(cmd, "PING") == 0) {
    responderComando(cmd, true);
  } else {
    responderComando(cmd, false);
  }
}

void leerComandos() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (largoComando > 0) {
        bufferComando[largoComando] = '\0';
        procesarComando(bufferComando);
        largoComando = 0;
      }
    } else if (largoComando < sizeof(bufferComando) - 1) {
      bufferComando[largoComando++] = c;
    }
  }
}

void detectarEventos() {
  static EstadoSistema estadoPrevio = MENU_PRINCIPAL;
  static int etapaPrevia = 0;

  EstadoSistema e = estadoActual;
  if (e != estadoPrevio) {
    if (e == PANTALLA_GAME_OVER) reportarEvento("donkeykong", "game_over");
    else if (e == PANTALLA_VICTORIA) reportarEvento("donkeykong", "victoria");
    else if (e == JUEGO_DONKEY_KONG && estadoPrevio != JUEGO_DONKEY_KONG) reportarEvento("donkeykong", "inicio");
    else if (e == MENU_PRINCIPAL) reportarEvento("sistema", "menu");
    estadoPrevio = e;
  }

  int etapa = (int)dkEtapaActual;
  if (e == JUEGO_DONKEY_KONG && etapa != etapaPrevia && etapaPrevia != 0) {
    reportarEvento("donkeykong", "etapa_completa");
  }
  etapaPrevia = (e == JUEGO_DONKEY_KONG) ? etapa : 0;
}

void telemetriaIniciar() {
  escribirLed(0, 0, 0);
  Serial.println("{\"tipo\":\"evento\",\"juego\":\"sistema\",\"evento\":\"arranque\",\"puntaje\":0,\"nivel\":0,\"vidas\":0}");
}

void telemetriaActualizar() {
  leerComandos();
  detectarEventos();
  actualizarLed();
  if (millis() - ultimaTelemetria >= INTERVALO_TELEMETRIA) {
    ultimaTelemetria = millis();
    enviarTelemetria();
  }
}
