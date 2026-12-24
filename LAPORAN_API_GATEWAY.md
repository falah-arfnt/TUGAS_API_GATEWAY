# LAPORAN TUGAS DABD: IMPLEMENTASI API GATEWAY MENGGUNAKAN NGINX

> **Catatan Penggunaan:** Dokumen ini disusun sebagai bahan lengkap penyusunan laporan tugas **DABD API Gateway**. Anda dapat langsung menyalinnya ke Microsoft Word / Google Docs / PDF, melengkapi bagian identitas mahasiswa, dan menambahkan tangkapan layar (*screenshot*) hasil eksekusi `test_gateway.ps1` setelah Docker Desktop dijalankan.

---

**Mata Kuliah:** DABD  
**Topik:** Perancangan dan Implementasi API Gateway Menggunakan NGINX  
**Nama Mahasiswa:** `[Isi Nama Anda]`  
**NIM:** `[Isi NIM Anda]`  
**Kelas:** `[Isi Kelas Anda]`  
**Dosen Pengampu:** `[Isi Nama Dosen]`  

---

## BAB I — PENDAHULUAN

### 1.1 Latar Belakang
Dalam pengembangan aplikasi modern berbasis arsitektur *microservices*, fungsionalitas sistem dipecah menjadi beberapa layanan independen (seperti layanan autentikasi, layanan produk, dan layanan pemesanan). Jika aplikasi *client* berkomunikasi langsung dengan masing-masing layanan tersebut, muncul beberapa permasalahan seperti:
1. *Client* harus mengetahui alamat dan port setiap layanan yang bisa berubah-ubah secara dinamis.
2. Mekanisme keamanan (autentikasi, otorisasi, pembatasan trafik, validasi input) harus ditulis berulang di setiap layanan.
3. Tidak ada titik kontrol terpusat untuk *load balancing*, penanganan kegagalan layanan (*fault tolerance*), serta pencatatan aktivitas (*logging*).

Untuk mengatasi masalah tersebut, digunakan pola arsitektur **API Gateway** sebagai satu pintu masuk utama (*single entry point*) di depan seluruh layanan *backend*. Pada tugas ini, API Gateway diimplementasikan menggunakan **NGINX** (dengan modul **NJS / NGINX JavaScript**) yang dipadukan dengan orkestrasi container **Docker Compose** untuk mendemonstrasikan 11 kapabilitas utama API Gateway: *Reverse Proxy, Authentication, Authorization, Rate Limiter, Request Validation, Service Discovery, Load Balancing, Health Check, Circuit Breaker,* dan *Logging*.

### 1.2 Tujuan
1. Memahami peran dan cara kerja API Gateway pada arsitektur *microservices*.
2. Mengimplementasikan API Gateway berbasis NGINX yang memenuhi seluruh komponen fungsional dan non-fungsional yang dipersyaratkan.
3. Menguji ketahanan, keamanan, serta keterlacakan (*observability*) sistem melalui skenario pengujian terstruktur.

---

## BAB II — LANDASAN TEORI

Berikut ringkasan konsep dari 11 komponen yang diimplementasikan pada tugas ini:

1. **API Gateway (NGINX):** Gerbang tunggal (`http://localhost:8888`) yang menerima seluruh permintaan HTTP dari *client*, menerapkan kebijakan lintas layanan (*cross-cutting concerns*), lalu mengarahkan permintaan ke *microservice* tujuan.
2. **Reverse Proxy:** Mekanisme di mana server perantara menerima permintaan *client* dan meneruskannya ke server internal (*upstream*), sehingga alamat IP dan port asli layanan *backend* tersembunyi dari publik.
3. **Authentication (Autentikasi):** Proses verifikasi identitas *client* (misalnya menggunakan token JWT `Bearer` atau `X-API-Key`) untuk memastikan pemanggil adalah pengguna yang sah.
4. **Authorization (Otorisasi):** Proses pengecekan hak akses pengguna yang telah terautentikasi berdasarkan peran (*Role-Based Access Control / RBAC*), seperti membedakan hak akses `admin` dan `user`.
5. **Rate Limiter:** Pembatasan jumlah permintaan dari *client* dalam rentang waktu tertentu (menggunakan algoritma *Leaky Bucket* pada NGINX) untuk melindungi layanan dari lonjakan trafik berlebih, *spam*, atau *brute-force*.
6. **Request Validation:** Pemeriksaan kelayakan permintaan di lapisan gateway (metode HTTP, ukuran *payload*, header `Content-Type`, serta struktur dan tipe data JSON) sebelum diteruskan ke *backend*.
7. **Service Discovery:** Mekanisme pendaftaran dan penemuan alamat layanan secara dinamis agar API Gateway mengetahui lokasi serta status instans *backend* yang sedang aktif.
8. **Load Balancing:** Pendistribusian beban trafik ke beberapa replika layanan yang sama (pada tugas ini menggunakan algoritma `least_conn` ke 2 instans `product-service`).
9. **Health Check:** Pemantauan kesehatan instans *backend* secara berkala (*Active Health Check*) maupun berdasarkan kegagalan respons trafik (*Passive Health Check*) agar request tidak dikirim ke instans yang mati.
10. **Circuit Breaker:** Pola ketahanan (*resilience*) dengan tiga status (`CLOSED`, `OPEN`, `HALF-OPEN`) yang memutus aliran request ke layanan yang terus gagal agar tidak terjadi kegagalan berantai (*cascading failure*).
11. **Logging:** Pencatatan seluruh aktivitas permintaan, respons, waktu proses, identitas pengguna, dan error secara terstruktur (format JSON) untuk kebutuhan audit dan *debugging*.

---

## BAB III — PERANCANGAN SISTEM

### 3.1 Arsitektur Sistem

Seluruh komponen dijalankan dalam jaringan internal Docker (`gateway-net`), dan hanya port `8888` (mengarah ke port container `8080`) milik `api-gateway` yang diekspos ke host (`localhost:8888`). Layanan *backend* tidak dapat diakses langsung dari luar tanpa melewati API Gateway.

```mermaid
flowchart LR
    C["Client / Penguji"] -->|"HTTP :8080"| GW["NGINX API Gateway (njs + Rate Limit + Logging)"]
    GW -->|"auth_request /_auth"| AUTH["auth-service (:4000)"]
    GW -->|"Load Balancing (least_conn)"| P1["product-service-1 (:5001)"]
    GW -->|"Load Balancing (least_conn)"| P2["product-service-2 (:5002)"]
    GW -->|"Reverse Proxy"| ORD["order-service (:5003)"]
    AUTH -->|"Register & Heartbeat"| REG["service-registry (:8500)"]
    P1 -->|"Register & Heartbeat"| REG
    P2 -->|"Register & Heartbeat"| REG
    ORD -->|"Register & Heartbeat"| REG
    REG -->|"Active Health Check /health (5s)"| P1
    REG -->|"Active Health Check /health (5s)"| P2
    GW -.->|"Sync upstreams.conf (5s) & Reload"| REG
```

### 3.2 Struktur Direktori Proyek

| Path | Peran |
|------|-------|
| `docker-compose.yml` | Mendefinisikan seluruh container layanan, jaringan `gateway-net`, dan volume `./logs` |
| `gateway/Dockerfile` | Image `nginx:1.27-alpine` dengan konfigurasi NGINX, modul `njs`, dan entrypoint |
| `gateway/nginx.conf` | Konfigurasi global: modul `njs`, format log JSON, rate limit zones, dan shared memory circuit breaker |
| `gateway/conf.d/default.conf` | Definisi routing, reverse proxy, `auth_request`, timeout, failover, dan JSON error pages |
| `gateway/njs/gateway.js` | Skrip NGINX JavaScript untuk *Request Validation* dan *Circuit Breaker* |
| `gateway/entrypoint.sh` | Menjalankan NGINX serta loop sinkronisasi *Service Discovery* dari `service-registry` |
| `services/service_registry/app.py` | Layanan *Service Registry* dan *Active Health Check* (port `8500`) |
| `services/auth_service/app.py` | Layanan penerbitan JWT, validasi token/API Key, dan otorisasi RBAC (port `4000`) |
| `services/product_service/app.py` | Layanan produk dengan 2 replika (port `5001` & `5002`) dan endpoint simulasi gangguan |
| `services/order_service/app.py` | Layanan pemesanan yang membaca konteks user hasil otentikasi gateway (port `5003`) |
| `test_gateway.ps1` | Skrip pengujian otomatis berbasis PowerShell untuk seluruh 11 komponen |

### 3.3 Daftar Layanan dan Port Internal

| Container | Nama Layanan | Port Internal | Keterangan |
|-----------|--------------|---------------|------------|
| `dabd-api-gateway` | `api-gateway` | `8080` (ekspos ke host `8080`) | Pintu masuk tunggal berbasis `nginx:1.27-alpine` |
| `dabd-service-registry` | `service-registry` | `8500` | Penyimpan daftar instans & pengecek `/health` aktif |
| `dabd-auth-service` | `auth-service` | `4000` | Login JWT (`HS256`), verifikasi API Key & RBAC |
| `dabd-product-service-1` | `product-service-1` | `5001` | Replika 1 layanan produk |
| `dabd-product-service-2` | `product-service-2` | `5002` | Replika 2 layanan produk |
| `dabd-order-service` | `order-service` | `5003` | Layanan transaksi order |

### 3.4 Alur Pemrosesan Request di API Gateway
1. Request masuk ke NGINX port `8080`, diberi identitas unik `$request_id` (`X-Request-ID`).
2. **Rate Limiter** mengevaluasi laju request per IP (`limit_req` dan `limit_conn`). Jika melewati batas, gateway langsung membalas `429 Too Many Requests`.
3. Untuk rute terproteksi (`/api/products` dan `/api/orders`), NGINX menjalankan subrequest internal **`auth_request /_auth`** ke `auth-service`.
   - Jika kredensial tidak ada/tidak valid $\rightarrow$ `401 Unauthorized`.
   - Jika role tidak diizinkan $\rightarrow$ `403 Forbidden`.
   - Jika lolos $\rightarrow$ header `X-User-Id`, `X-Username`, dan `X-User-Role` disimpan ke variabel NGINX.
4. Request masuk ke handler **`njs`** (`gateway.handleProducts` atau `gateway.handleOrders`):
   - **Request Validation:** Memeriksa metode HTTP, `Content-Type: application/json`, serta tipe dan nilai field JSON. Jika tidak valid $\rightarrow$ `400 Bad Request` atau `405 Method Not Allowed`.
   - **Circuit Breaker:** Memeriksa state sirkuit pada `ngx.shared.cb_state`. Jika `OPEN` dan masa tunggu (`15 detik`) belum habis $\rightarrow$ langsung mengembalikan `503 Service Unavailable`.
5. Request diteruskan melalui **Reverse Proxy** (`/_proxy/products` atau `/_proxy/orders`) ke `upstream` yang diperbarui dinamis oleh **Service Discovery** dan didistribusikan oleh **Load Balancer** (`least_conn`).
6. Aktivitas lengkap dicatat oleh **Logging** dalam format JSON ke `/var/log/nginx/access.log` dan `stdout`.

---

## BAB IV — IMPLEMENTASI FITUR API GATEWAY

### 4.1 API Gateway & Reverse Proxy
Pada `gateway/conf.d/default.conf`, seluruh layanan diakses melalui satu host `localhost:8888` (port internal NGINX `8080`). NGINX meneruskan header standar proxy agar layanan *backend* tetap mengetahui IP asli pengirim dan ID pelacakan request:

```nginx
proxy_http_version 1.1;
proxy_set_header Connection "";
proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_set_header X-Request-ID $request_id;
```

Rute internal seperti `/_proxy/products` melakukan `rewrite` path dan meneruskan permintaan ke blok `upstream product_upstream`.

### 4.2 Authentication (JWT & API Key)
Karena NGINX Open Source tidak memiliki modul validasi JWT bawaan, autentikasi diimplementasikan menggunakan directive `auth_request /_auth;` pada `gateway/conf.d/default.conf` yang menghubungi `auth-service` (`/verify`).

`services/auth_service/app.py` mendukung dua metode autentikasi:
1. **JWT (`Authorization: Bearer <token>`)** menggunakan algoritma `HS256` dengan masa berlaku `3600` detik yang diperoleh dari `POST /api/auth/login`.
2. **API Key (`X-API-Key`)** menggunakan kunci terdaftar (`ak-admin-secret-001` atau `ak-user-secret-002`).

Jika token/API Key tidak disertakan atau tidak valid, `auth-service` mengembalikan `401`, dan NGINX menerjemahkannya melalui `@error401` menjadi JSON terstruktur.

### 4.3 Authorization (Role-Based Access Control)
Pada subrequest `/_auth`, NGINX mengirim rute dan metode asli request melalui header `X-Original-URI` dan `X-Original-Method`. Fungsi `is_authorized(role, method, uri)` pada `services/auth_service/app.py` memeriksa izin berikut:
- `/api/products`:
  - `GET`, `HEAD`, `OPTIONS`: diizinkan untuk `admin` dan `user` (`budi`).
  - `POST`, `PUT`, `PATCH`, `DELETE`: hanya diizinkan untuk `admin`. Jika diakses `user`, dikembalikan `403 Forbidden`.
- `/api/orders`:
  - `GET`, `POST`: diizinkan untuk `admin` dan `user`.
  - `PUT`, `PATCH`, `DELETE`: hanya diizinkan untuk `admin`.

Setelah lolos, `auth-service` mengirim header `X-User-Id`, `X-Username`, dan `X-User-Role` yang diteruskan NGINX ke layanan *backend* via `auth_request_set` dan `proxy_set_header`. Pada `order-service`, header tersebut digunakan untuk membatasi agar role `user` hanya melihat order miliknya sendiri, sedangkan `admin` melihat semua order.

### 4.4 Rate Limiter
Dikonfigurasi di `gateway/nginx.conf` menggunakan algoritma *Leaky Bucket*:
- `api_rate_limit`: batas `10r/s` per alamat IP (`$binary_remote_addr`), dengan `burst=5 nodelay` pada `/api/products` dan `/api/orders`.
- `auth_rate_limit`: batas lebih ketat `5r/s` dengan `burst=3 nodelay` pada `/api/auth/login` untuk mencegah serangan *brute-force*.
- `conn_limit`: membatasi koneksi paralel per IP (maksimal `10` untuk login dan `20` untuk API).
- Status penolakan diatur ke `429` (`limit_req_status 429;`) dengan respons JSON dari `@error429`.

### 4.5 Request Validation
Validasi permintaan dilakukan berlapis di NGINX dan modul `njs` (`gateway/njs/gateway.js`):
1. **Ukuran Payload:** `client_max_body_size 1m;` pada `gateway/nginx.conf` (melebihi 1 MB menghasilkan `413 Payload Too Large`).
2. **Metode HTTP:** Menolak metode selain yang diizinkan (misal selain `GET`/`POST`) dengan `405 Method Not Allowed`.
3. **Header & Sintaks JSON (`parseJsonBody`):** Mewajibkan `Content-Type: application/json`, body tidak boleh kosong, dan harus berupa JSON object valid.
4. **Validasi Skema Field:**
   - `POST /api/auth/login`: `username` dan `password` wajib berupa string non-kosong.
   - `POST /api/products`: `name` wajib string minimal 2 karakter, `price` wajib angka positif (`> 0`), dan `stock` wajib bilangan bulat non-negatif (`>= 0`).
   - `POST /api/orders`: `product_id` dan `quantity` wajib bilangan bulat positif (`> 0`).

### 4.6 Service Discovery
Setiap *microservice* memiliki thread `register_loop()` yang secara periodik (setiap 10 detik) mengirim data `service`, `host`, `port`, `weight`, dan `health_path` ke `POST http://service-registry:8500/register`.

Pada sisi gateway, `gateway/entrypoint.sh` menjalankan proses latar belakang setiap 5 detik untuk mengambil daftar `upstream` terbaru dari `http://service-registry:8500/upstreams.conf`. Jika terjadi perubahan topologi instans yang sehat, skrip memvalidasi konfigurasi (`nginx -t`) lalu melakukan *hot reload* (`nginx -s reload`) tanpa memutus koneksi yang sedang berjalan. Selain itu, `resolver 127.0.0.11 valid=5s ipv6=off;` disiapkan untuk resolusi DNS internal Docker.

### 4.7 Load Balancing
`service-registry` menyusun blok `upstream` untuk NGINX dengan algoritma `least_conn;` (*Least Connections*), yang mengarahkan permintaan ke instans dengan jumlah koneksi aktif paling sedikit:

```nginx
upstream product_upstream {
    least_conn;
    server product-service-1:5001 weight=1 max_fails=2 fail_timeout=10s;
    server product-service-2:5002 weight=1 max_fails=2 fail_timeout=10s;
    keepalive 16;
}
```

Setiap respons dari `product-service` menyertakan field `served_by` (`product-service-1` atau `product-service-2`) serta header `X-Served-By` sehingga distribusi beban dapat diamati secara langsung.

### 4.8 Health Check
Sistem menggabungkan dua mekanisme pemeriksaan kesehatan:
1. **Active Health Check:** Thread `active_health_check_loop()` di `services/service_registry/app.py` melakukan HTTP `GET /health` ke setiap instans terdaftar setiap **5 detik**. Instans yang gagal merespons `2xx` ditandai `status: "critical"` (`healthy: false`) dan dikeluarkan dari daftar instans sehat pada `/upstreams.conf`.
2. **Passive Health Check:** Konfigurasi `max_fails=2 fail_timeout=10s` dan `proxy_next_upstream error timeout http_502 http_503 http_504;` di NGINX membuat NGINX otomatis menandai instans bermasalah selama 10 detik setelah 2 kegagalan berturut-turut dan mengalihkan request ke instans sehat lainnya.

Status seluruh instans dapat dipantau melalui endpoint `GET /gateway/discovery`.

### 4.9 Circuit Breaker
Diimplementasikan penuh menggunakan **NGINX JavaScript (`njs`)** dengan penyimpanan *shared dictionary* antar-worker (`js_shared_dict_zone zone=cb_state:1m type=string timeout=300s;`) pada fungsi `callWithCircuitBreaker` di `gateway/njs/gateway.js`:
- **CLOSED (Normal):** Request diteruskan ke *upstream*. Jika berhasil (`status < 500`), penghitung kegagalan di-reset menjadi `0`.
- **OPEN (Terputus):** Jika *upstream* gagal (`status >= 500`) sebanyak **3 kali berturut-turut** (`FAILURE_THRESHOLD = 3`), sirkuit berubah ke `OPEN` selama **15 detik** (`COOLDOWN_MS = 15000`). Selama `OPEN`, NGINX langsung membalas `503 Service Unavailable (Circuit Breaker OPEN)` beserta header `Retry-After` tanpa membebani *backend*.
- **HALF-OPEN (Uji Pemulihan):** Setelah 15 detik berlalu, 1 request uji diizinkan masuk ke *upstream*. Jika berhasil, sirkuit kembali `CLOSED`; jika gagal, sirkuit kembali `OPEN`.

Status *Circuit Breaker* dapat dipantau melalui `GET /gateway/circuit-breaker`.

### 4.10 Logging
Pada `gateway/nginx.conf`, logging dikonfigurasi menggunakan `log_format json_analytics escape=json` yang mencatat 14 atribut dalam format JSON pada setiap request ke `/var/log/nginx/access.log` (tersimpan di folder `./logs/access.log` pada host) dan `stdout`:
- `timestamp`, `request_id`, `client_ip`, `method`, `uri`, `status`, `bytes_sent`, `request_time`, `upstream_addr`, `upstream_status`, `upstream_response_time`, `user_id`, `username`, `user_role`, dan `user_agent`.

---

## BAB V — PENGUJIAN DAN HASIL

### 5.1 Verifikasi Pra-Container (Telah Dijalankan)
Sebelum dijalankan di dalam Docker, komponen layanan *backend* dan skrip gateway telah diverifikasi:
1. **Validasi Sintaks Python (`python -m py_compile`):** Seluruh file `app.py` pada `service_registry`, `auth_service`, `product_service`, dan `order_service` terkompilasi tanpa error.
2. **Smoke Test Fungsional Backend:** Pengujian lokal seluruh service menghasilkan status **`ALL_BACKEND_SMOKE_TESTS_PASSED`**, memverifikasi pendaftaran otomatis ke `service-registry`, active health check `/health`, login JWT `admin` dan `budi`, verifikasi RBAC (`200` untuk `admin`, `403` untuk `budi` pada `POST /api/products`), endpoint `/api/products`, `/api/orders`, serta pembuatan otomatis `/upstreams.conf`.
3. **Validasi Sintaks `njs`:** `gateway/njs/gateway.js` lolos pengecekan sintaks JavaScript (`GATEWAY_JS_SYNTAX_OK`).

### 5.2 Skenario Pengujian End-to-End (`test_gateway.ps1`)
Jalankan container dengan `docker compose up --build -d` setelah Docker Desktop aktif, kemudian eksekusi `powershell -ExecutionPolicy Bypass -File .\test_gateway.ps1`. Berikut matriks pengujian untuk dokumentasi screenshot laporan Anda:

| No | Fitur yang Diuji | Skenario Uji di `test_gateway.ps1` | Hasil yang Diharapkan | Bukti Screenshot |
|----|------------------|-------------------------------------|-----------------------|------------------|
| 1 | API Gateway & Reverse Proxy | `GET /gateway/health` | Status `200 OK`, mengembalikan JSON daftar fitur gateway | `[Lampirkan Screenshot 1]` |
| 2 | Service Discovery | `GET /gateway/discovery` | Menampilkan 5 instans terdaftar (`auth-service`, `product-service-1`, `product-service-2`, `order-service`) berstatus `passing` | `[Lampirkan Screenshot 2]` |
| 3 | Authentication | `GET /api/products` tanpa token vs `POST /api/auth/login` | Tanpa token: `401 Unauthorized`; login valid: `200 OK` dengan `access_token` JWT | `[Lampirkan Screenshot 3]` |
| 4 | Authorization (RBAC) | `POST /api/products` memakai token `budi` (`user`) vs `admin` (`admin`) | User `budi` ditolak `403 Forbidden`; `admin` berhasil `201 Created` | `[Lampirkan Screenshot 4]` |
| 5 | Request Validation | `POST /api/products` dengan `name:"A"`, `price:-100`, `stock:"abc"` | Ditolak `400 Bad Request` dengan daftar pesan error per field | `[Lampirkan Screenshot 5]` |
| 6 | Load Balancing | `GET /api/products` dikirim 6 kali berturut-turut | Nilai `served_by` terdistribusi antara `product-service-1` dan `product-service-2` | `[Lampirkan Screenshot 6]` |
| 7 | Health Check & Failover | Panggil `POST /demo/product-1/down`, lalu kirim 4x `GET /api/products` | Request tetap sukses `200 OK` dan dialihkan ke `product-service-2` | `[Lampirkan Screenshot 7]` |
| 8 | Circuit Breaker | Matikan juga `product-2` (`POST /demo/product-2/down`), lalu kirim 5x `GET /api/products` | 3x gagal memicu sirkuit ke status `OPEN`; request ke-4 & ke-5 langsung dibalas `503` (*fail-fast*) | `[Lampirkan Screenshot 8]` |
| 9 | Rate Limiter | Kirim *burst* 20 request cepat ke `GET /api/orders` | Sebagian request berhasil `200 OK` dan sisanya diblokir dengan `429 Too Many Requests` | `[Lampirkan Screenshot 9]` |
| 10 | Logging | Membaca 5 baris terakhir file `./logs/access.log` | Tercatat log format JSON lengkap berisi `request_id`, `status`, `upstream_addr`, `username`, dan `user_role` | `[Lampirkan Screenshot 10]` |

---

## BAB VI — KESIMPULAN

1. **NGINX** bersama modul **`njs`** dan **Docker Compose** mampu berperan sebagai API Gateway yang lengkap untuk arsitektur *microservices*, memusatkan fungsi keamanan, manajemen trafik, dan observabilitas di satu titik masuk.
2. Kombinasi `auth_request` dengan `auth-service` memungkinkan NGINX Open Source melakukan *Authentication* (JWT & API Key) sekaligus *Authorization* (RBAC) secara efisien sebelum request menyentuh layanan bisnis.
3. Integrasi `service-registry` dengan *Active Health Check* dan hot-reload `upstreams.conf`, ditambah *Passive Health Check* dan *Circuit Breaker* pada `njs`, meningkatkan keandalan sistem sehingga kegagalan sebagian instans *backend* tidak melumpuhkan keseluruhan aplikasi.
4. Pencatatan log dalam format JSON mempermudah pelacakan setiap transaksi melalui `request_id`, identitas pengguna, serta waktu respons *upstream*.
