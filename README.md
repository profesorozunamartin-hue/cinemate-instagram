# CineMATE Instagram
Automatizador independiente. Solo lee el catálogo público de CineMATE; no escribe en la plataforma.

## Primer paso
Actions → Preparar catálogo y placas → Run workflow. Genera hasta 50 placas JPEG 1080 × 1350 y el panel estático en `public/`. No publica en Instagram. Las imágenes inaccesibles se omiten y se prueban otras del mismo grupo. Se conserva un registro por ID y se evita repetir título/año normalizado.

## Panel
En Cloudflare Pages conectar este repositorio, rama main, sin framework ni comando de build, directorio de salida `public`. El panel es de lectura pública: no contiene credenciales ni permite publicar. El historial técnico queda en `state.json`.

## Activación posterior
Crear cuenta profesional de Instagram y configurar permisos de Meta. En Settings → Secrets and variables → Actions guardar IG_ACCESS_TOKEN e IG_USER_ID como secrets; configurar variables IG_GRAPH_VERSION (versión autorizada por la app, ej. v25.0), IG_GRAPH_HOST (graph.facebook.com o graph.instagram.com) y PUBLIC_BASE_URL (dirección HTTPS del proyecto Pages, sin barra final). No compartir tokens por chat ni en el repositorio.

Revisar las placas y los derechos de las imágenes; agregar sus identificadores a approved_ids en config.json. Cambiar enabled a true para habilitar publicaciones. No activar approved_all sin autorización sobre todas las imágenes. El horario es 10:00, 15:00 y 21:00 de Argentina, con hasta cinco placas por turno y quince por día, con posible demora de GitHub Actions. Solo se publican placas aprobadas y disponibles; se conserva el límite por turno ante reejecuciones. Si falla una emisión se bloquea su reintento ambiguo hasta revisar el contenedor y el historial en Instagram.

El sistema genera una variante de la plantilla aprobada (azul oscuro, mate, dorado, afiche a la izquierda, ficha a la derecha y cartel rojo). La revisión visual del primer lote es obligatoria. La disponibilidad de imágenes y videos externos depende de sus proveedores.
