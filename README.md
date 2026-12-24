# DABD API Gateway — NGINX Microservices Gateway

Implementasi lengkap **API Gateway menggunakan NGINX** (`nginx:1.27-alpine` + `njs`) dengan arsitektur microservices berbasis **Docker Compose** yang mencakup seluruh 11 komponen tugas:

1. **API Gateway (NGINX)**
2. **Reverse Proxy**
3. **Authentication** (JWT & API Key)
4. **Authorization** (Role-Based Access Control / RBAC)
5. **Rate Limiter** (Leaky Bucket per IP + burst)
6. **Request Validation** (HTTP Method, Payload Size, `Content-Type`, dan JSON Schema Validation via `njs`)
7. **Service Discovery** (Service Registry dinamis + hot-reload NGINX upstream)
8. **Load Balancing** (`least_conn` across multiple `product-service` instances)
9. **Health Check** (Active Health Check oleh `service-registry` + Passive Health Check di NGINX `upstream`)
10. **Circuit Breaker** (State machine `CLOSED` $\rightarrow$ `OPEN` $\rightarrow$ `HALF-OPEN` via `njs` + shared dict)
11. **Logging** (Structured JSON Access Log & Error Log)

---

## Arsitektur Sistem

```text
                    +-------------------------------------------------------+
                    |              NGINX API Gateway (:8080)                |
   Client --------> |  - Rate Limiter (limit_req / limit_conn)              |
                    |  - AuthN & AuthZ (auth_request -> /_auth)             |
                    |  - Request Validation (njs: schema, method, headers)  |
                    |  - Circuit Breaker (njs: CLOSED / OPEN / HALF-OPEN)   |
                    |  - Reverse Proxy & Load Balancer (least_conn)         |
                    |  - JSON Access & Error Logging                        |
                    +------+-------------------+--------------------+-------+
                           |                   |                    |
           +---------------+       +-----------+-------+            +---------------+
           v                       v                   v                            v
+--------------------+   +------------------+  +------------------+       +-------------------+
|   auth-service     |   | product-service-1|  | product-service-2|       |   order-service   |
|     (:4000)        |   |     (:5001)      |  |     (:5002)      |       |     (:5003)       |
+---------+----------+   +--------+---------+  +--------+---------+       +---------+---------+
          |                       |                     |                           |
          +-----------------------+----------+----------+---------------------------+
                                             | register & active health check (/health)
                                             v
                                 +-----------------------+
                                 |   service-registry    |
                                 |        (:8500)        |
                                 +-----------------------+
```

---

## Pemetaan 11 Komponen ke Implementasi

| No | Komponen | Implementasi | Lokasi File |
|----|----------|--------------|-------------|
| 1 | **API Gateway** | Single entry point di `http://localhost:8888` (container `:8080`) untuk semua service | `gateway/conf.d/default.conf` |
| 2 | **Reverse Proxy** | `proxy_pass` ke container internal dengan header `X-Real-IP`, `X-Forwarded-For`, `X-Request-ID` | `gateway/conf.d/default.conf` |
| 3 | **Authentication** | Subrequest `auth_request /_auth` memvalidasi JWT (`Bearer`) atau `X-API-Key` | `gateway/conf.d/default.conf`, `services/auth_service/app.py` |
| 4 | **Authorization** | RBAC (`admin` vs `user`): `POST /api/products` hanya untuk `admin`, `GET` untuk `user` & `admin` | `services/auth_service/app.py` |
| 5 | **Rate Limiter** | `limit_req_zone` (`10r/s` API, `5r/s` login) & `limit_conn_zone`, balas `429` JSON | `gateway/nginx.conf`, `gateway/conf.d/default.conf` |
| 6 | **Request Validation** | `client_max_body_size 1m`, cek method, `Content-Type: application/json`, dan validasi field JSON di `njs` | `gateway/njs/gateway.js`, `gateway/nginx.conf` |
| 7 | **Service Discovery** | Service mendaftar ke `service-registry:8500`, `entrypoint.sh` sync `upstreams.conf` & reload NGINX | `services/service_registry/app.py`, `gateway/entrypoint.sh` |
| 8 | **Load Balancing** | Blok `upstream product_upstream` (`least_conn`) membagi trafik ke `product-service-1` & `product-service-2` | `services/service_registry/app.py` |
| 9 | **Health Check** | Active Health Check setiap 5 detik ke `/health` + Passive Health Check (`max_fails=2 fail_timeout=10s`) | `services/service_registry/app.py` |
| 10 | **Circuit Breaker** | `njs` + `js_shared_dict_zone`: `3x` gagal beruntun memutus sirkuit (`OPEN` 15 detik), lalu `HALF-OPEN` | `gateway/njs/gateway.js`, `gateway/nginx.conf` |
| 11 | **Logging** | `log_format json_analytics` menulis log JSON lengkap ke stdout dan `./logs/access.log` | `gateway/nginx.conf`, `docker-compose.yml` |

---

## Cara Menjalankan

Pastikan **Docker Desktop** sudah berjalan, lalu jalankan di folder `TUGAS_API_GATEWAY`:

```powershell
docker compose up --build -d
```

Cek semua container berjalan:

```powershell
docker compose ps
```

---

## Cara Menguji Semua 11 Fitur

Jalankan skrip pengujian otomatis yang sudah disediakan:

```powershell
powershell -ExecutionPolicy Bypass -File .\test_gateway.ps1
```

### Akun Demo (Authentication & Authorization)
- **Admin:** `username: admin`, `password: admin123` (atau header `X-API-Key: ak-admin-secret-001`)
- **User biasa:** `username: palah`, `password: user123` (atau header `X-API-Key: ak-user-secret-002`)

### Endpoint Penting
- `GET /gateway/health` — Cek status API Gateway
- `GET /gateway/discovery` — Lihat daftar service yang terdaftar & status health check-nya
- `GET /gateway/circuit-breaker` — Lihat status Circuit Breaker (`CLOSED` / `OPEN` / `HALF-OPEN`)
- `POST /api/auth/login` — Login untuk mendapatkan JWT token
- `GET /api/products` — List produk (authenticated, load-balanced)
- `POST /api/products` — Tambah produk (hanya role `admin` + JSON schema validation)
- `GET /api/orders` & `POST /api/orders` — Order service
- `POST /demo/product-1/down`, `/demo/product-1/up`, `/demo/product-2/down`, `/demo/product-2/up` — Simulasi gangguan untuk menguji Health Check & Circuit Breaker

### Menghentikan Container
```powershell
docker compose down
```
