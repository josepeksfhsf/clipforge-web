# Video desde texto (Wan 2.2 Fast en Replicate)

Módulo opcional. No se activa sin ambas credenciales. Configura en Render, nunca en GitHub:

| Variable | Uso |
|---|---|
| `REPLICATE_API_TOKEN` | Token de API de Replicate. Cada generación puede generar un cargo. |
| `CLIPFORGE_OWNER_KEY` | Secreto aleatorio con un mínimo obligatorio de **32 bytes UTF-8** (256 bits de material). Genera uno con un generador criptográfico; no uses frases, ejemplos ni secretos reutilizados. |
| `CLIPFORGE_AI_VIDEO_DAILY_LIMIT` | Límite de intentos en 24 horas por proceso (20 por defecto; 0 bloquea generaciones). Se reinicia al reiniciar el servidor. |

El generador solo se considera configurado cuando existen el token de Replicate y una clave de propietario de al menos 32 bytes UTF-8. Una clave más corta deja el módulo deshabilitado y las solicitudes responden HTTP 503.

El modelo genera clips verticales 480 × 832, sin audio añadido por ClipForge. Descarga el MP4 al terminar porque el proveedor elimina los resultados temporales. La interfaz permite retomar una consulta dentro de la misma página sin volver a generar. Si falla el envío inicial, comprueba el historial de Replicate antes de reintentar para evitar cargos duplicados.

Esta clave es una protección compartida de propietario, **no es autenticación multiusuario** ni proporciona propiedad individual de trabajos. La cuota también es por proceso y no es persistente. Mantén desactivado el generador en la beta pública hasta incorporar autenticación individual, almacenamiento durable y cuotas persistentes. No compartas la clave del propietario. La descarga rechaza redirecciones y dominios fuera de replicate.delivery.

Modelo: https://replicate.com/wan-video/wan-2.2-t2v-fast
