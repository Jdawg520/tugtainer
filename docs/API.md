# API

The backend API is served under the `/api` base path.

- Swagger UI: `/api/docs`
- Redoc UI: `/api/redoc`

## Public endpoints

- `GET /api/public/health`
- `GET /api/public/version`
- `GET /api/public/summary` (requires `ENABLE_PUBLIC_API=true`)
- `GET /api/public/update_count` (requires `ENABLE_PUBLIC_API=true`)
- `GET /api/public/is_update_available` (requires `ENABLE_PUBLIC_API=true`)

`update_count` counts containers and Swarm services. A service reported by several managers of one cluster counts once. A host whose agent is unreachable is left out, and the error is logged.
