# Video desde texto (Wan 2.2 Fast en Replicate)

Módulo opcional. No se activa sin ambas credenciales. Configura en Render, nunca en GitHub:

| Variable | Uso |
|---|---|
| `REPLICATE_API_TOKEN` | Token de API de Replicate. Cada generación puede generar un cargo. |
| `CLIPFORGE_OWNER_KEY` | Clave privada aleatoria de al menos 16 caracteres; se recomienda 32 bytes aleatorios. |
| `CLIPFORGE_AI_VIDEO_DAILY_LIMIT` | Límite de intentos en 24 horas por proceso (20 por defecto; 0 bloquea generaciones). Se reinicia al reiniciar el servidor. |

El modelo genera clips verticales 480 × 832, sin audio añadido por ClipForge. Descarga el MP4 al terminar porque el proveedor elimina los resultados temporales. La interfaz permite retomar una consulta dentro de la misma página sin volver a generar. Si falla el envío inicial, comprueba el historial de Replicate antes de reintentar para evitar cargos duplicados.

No es autenticación multiusuario ni una cuota persistente. Mantén desactivado hasta verificar costos, límites y pruebas. No compartas la clave del propietario. La descarga rechaza redirecciones y dominios fuera de replicate.delivery.

Modelo: https://replicate.com/wan-video/wan-2.2-t2v-fast
