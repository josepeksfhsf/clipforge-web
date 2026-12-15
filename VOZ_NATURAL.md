# Voz natural (ElevenLabs)

Configura estas variables de entorno en Render, nunca en el repositorio:

| Variable | Obligatoria | Uso |
|---|---|---|
| `ELEVENLABS_API_KEY` | Sí | Clave de API privada. |
| `ELEVENLABS_VOICE_ID` | Sí | ID de voz autorizada elegida en ElevenLabs. |
| `ELEVENLABS_MODEL_ID` | No | Por defecto `eleven_multilingual_v2`. |
| `CLIPFORGE_VOICE_HOURLY_LIMIT` | No | Tope por proceso: 30 llamadas por hora por defecto; 0 desactiva las llamadas. |

La opción aparece cuando se configuran clave e ID válidos. Solo se envía el texto, nunca el video. El límite se reinicia con el proceso y no es una cuota por usuario. Antes de activar la integración, confirma costos, consentimiento de voz y permiso de uso comercial. Mantén la voz natural desactivada en la beta pública hasta incorporar autenticación y cuotas persistentes.

La exportación a 60 FPS repite cuadros cuando el original tiene menos; no usa interpolación de movimiento.
