#pragma once

// Cinco melodias originales para buzzer pasivo monofonico.
struct MusNota { uint8_t midi; uint8_t duracion; };
#define MUS_NOTA(n,d) {n,d}
static const MusNota musMenu[] = {
  MUS_NOTA(76,2), MUS_NOTA(79,2), MUS_NOTA(83,2), MUS_NOTA(79,2),
  MUS_NOTA(81,2), MUS_NOTA(84,2), MUS_NOTA(83,4), MUS_NOTA(79,2),
  MUS_NOTA(76,2), MUS_NOTA(74,2), MUS_NOTA(76,2), MUS_NOTA(79,4),
  MUS_NOTA(72,2), MUS_NOTA(76,2), MUS_NOTA(79,2), MUS_NOTA(84,2),
  MUS_NOTA(83,4), MUS_NOTA(79,4)
};
static const MusNota musBarriles[] = {
  MUS_NOTA(52,2), MUS_NOTA(64,2), MUS_NOTA(67,2), MUS_NOTA(64,2),
  MUS_NOTA(55,2), MUS_NOTA(67,2), MUS_NOTA(70,2), MUS_NOTA(67,2),
  MUS_NOTA(57,2), MUS_NOTA(69,2), MUS_NOTA(67,2), MUS_NOTA(64,2),
  MUS_NOTA(55,4), MUS_NOTA(52,4)
};
static const MusNota musFabrica[] = {
  MUS_NOTA(48,2), MUS_NOTA(48,1), MUS_NOTA(55,2), MUS_NOTA(48,1),
  MUS_NOTA(51,2), MUS_NOTA(58,2), MUS_NOTA(55,2), MUS_NOTA(48,2),
  MUS_NOTA(46,2), MUS_NOTA(53,1), MUS_NOTA(53,1), MUS_NOTA(58,2),
  MUS_NOTA(51,2), MUS_NOTA(48,4)
};
static const MusNota musAscensores[] = {
  MUS_NOTA(69,1), MUS_NOTA(72,1), MUS_NOTA(76,2), MUS_NOTA(75,1),
  MUS_NOTA(72,1), MUS_NOTA(69,2), MUS_NOTA(67,1), MUS_NOTA(71,1),
  MUS_NOTA(74,2), MUS_NOTA(76,1), MUS_NOTA(79,1), MUS_NOTA(81,2),
  MUS_NOTA(79,2), MUS_NOTA(76,2), MUS_NOTA(74,4)
};
static const MusNota musRemaches[] = {
  MUS_NOTA(45,2), MUS_NOTA(57,2), MUS_NOTA(60,2), MUS_NOTA(64,2),
  MUS_NOTA(63,2), MUS_NOTA(60,2), MUS_NOTA(57,2), MUS_NOTA(52,2),
  MUS_NOTA(53,2), MUS_NOTA(60,2), MUS_NOTA(65,2), MUS_NOTA(64,2),
  MUS_NOTA(60,2), MUS_NOTA(57,2), MUS_NOTA(52,4), MUS_NOTA(45,4)
};
#undef MUS_NOTA

static SemaphoreHandle_t musMutex = nullptr;
static int musTema = -1;
static size_t musIndice = 0;
static unsigned long musProxima = 0;
static unsigned long musEfectoHasta = 0;
static bool musNotaSonando = false;

void musicaIniciar() {
  musMutex = xSemaphoreCreateMutex();
}

void musicaEfecto(unsigned int frecuencia, unsigned long duracion) {
  if (musMutex == nullptr) return;
  xSemaphoreTake(musMutex, portMAX_DELAY);
  tone(BUZZER, frecuencia, duracion);
  musEfectoHasta = millis() + duracion;
  musNotaSonando = false;
  xSemaphoreGive(musMutex);
}

void musicaActualizar(int tema) {
  if (musMutex == nullptr) return;
  if (xSemaphoreTake(musMutex, 0) != pdTRUE) return;
  unsigned long ahora = millis();
  if (tema != musTema) {
    musTema = tema;
    musIndice = 0;
    musProxima = ahora;
    musNotaSonando = false;
    // No interrumpir efectos existentes al entrar en un nuevo tema.
    if ((long)(musEfectoHasta - ahora) <= 0) noTone(BUZZER);
  }
  if (tema < 0) {
    if ((long)(ahora - musEfectoHasta) >= 0 && musNotaSonando) {
      noTone(BUZZER);
      musNotaSonando = false;
    }
    xSemaphoreGive(musMutex);
    return;
  }
  if ((long)(musEfectoHasta - ahora) > 0) {
    musProxima = musEfectoHasta;
    xSemaphoreGive(musMutex);
    return;
  }
  if ((long)(ahora - musProxima) >= 0) {
    const MusNota *notas = nullptr;
    size_t cantidad = 0;
    switch (tema) {
      case 0: notas=musMenu; cantidad=sizeof(musMenu)/sizeof(musMenu[0]); break;
      case 1: notas=musBarriles; cantidad=sizeof(musBarriles)/sizeof(musBarriles[0]); break;
      case 2: notas=musFabrica; cantidad=sizeof(musFabrica)/sizeof(musFabrica[0]); break;
      case 3: notas=musAscensores; cantidad=sizeof(musAscensores)/sizeof(musAscensores[0]); break;
      case 4: notas=musRemaches; cantidad=sizeof(musRemaches)/sizeof(musRemaches[0]); break;
    }
    if (notas != nullptr && cantidad != 0) {
      const MusNota &nota = notas[musIndice];
      float frecuencia = 440.0f * powf(2.0f, ((int)nota.midi - 69) / 12.0f);
      unsigned long duracion = nota.duracion * 135UL;
      tone(BUZZER, (unsigned int)(frecuencia + 0.5f), duracion > 25 ? duracion - 20 : duracion);
      musNotaSonando = true;
      musProxima = ahora + duracion;
      musIndice = (musIndice + 1) % cantidad;
    }
  }
  xSemaphoreGive(musMutex);
}
