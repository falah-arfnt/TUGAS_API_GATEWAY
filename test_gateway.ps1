$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
$BaseUrl = "http://localhost:8888"

function Invoke-Api {
    param(
        [string]$Method = "GET",
        [string]$Path,
        [hashtable]$Headers = @{},
        [string]$Body = $null
    )
    $uri = "$BaseUrl$Path"
    try {
        if ($Body) {
            $resp = Invoke-WebRequest -Uri $uri -Method $Method -Headers $Headers -Body $Body -ContentType "application/json" -UseBasicParsing
        } else {
            $resp = Invoke-WebRequest -Uri $uri -Method $Method -Headers $Headers -UseBasicParsing
        }
        return @{
            Status = [int]$resp.StatusCode
            Headers = $resp.Headers
            Body = ($resp.Content | ConvertFrom-Json)
            Raw = $resp.Content
        }
    } catch {
        $ex = $_.Exception
        $rawBody = ""
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
            $rawBody = $_.ErrorDetails.Message
        } elseif ($ex.Response) {
            try {
                $stream = $ex.Response.GetResponseStream()
                if ($stream.CanSeek) { $stream.Position = 0 }
                $reader = New-Object System.IO.StreamReader($stream)
                $rawBody = $reader.ReadToEnd()
            } catch {}
        }
        if ($ex.Response) {
            $parsed = $null
            try { $parsed = $rawBody | ConvertFrom-Json } catch {}
            return @{
                Status = [int]$ex.Response.StatusCode
                Headers = $ex.Response.Headers
                Body = $parsed
                Raw = $rawBody
            }
        }
        return @{
            Status = 0
            Headers = @{}
            Body = $null
            Raw = $_.ToString()
        }
    }
}

Write-Host "=====================================================" -ForegroundColor Cyan
Write-Host "  UJI COBA 11 FITUR DABD API GATEWAY (NGINX)" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan

# 1. Gateway Health & Reverse Proxy
Write-Host "`n[1] API Gateway & Health Check (/gateway/health)" -ForegroundColor Yellow
$res = Invoke-Api -Method "GET" -Path "/gateway/health"
Write-Host "Status: $($res.Status) | Body: $($res.Raw)"

# 2. Service Discovery
Write-Host "`n[2] Service Discovery (/gateway/discovery)" -ForegroundColor Yellow
$disc = Invoke-Api -Method "GET" -Path "/gateway/discovery"
Write-Host "Status: $($disc.Status) | Registered Instances: $($disc.Body.total_instances) | Healthy: $($disc.Body.healthy_instances)"
foreach ($inst in $disc.Body.instances) {
    Write-Host "  - $($inst.id) | healthy=$($inst.healthy) | status=$($inst.status)"
}

# 3. Authentication - Tanpa Token (Harus 401)
Write-Host "`n[3] Authentication - Request tanpa token (expect 401)" -ForegroundColor Yellow
$unauth = Invoke-Api -Method "GET" -Path "/api/products"
Write-Host "Status: $($unauth.Status) | Body: $($unauth.Raw)"

# Login User & Admin
Write-Host "`n[3b] Login sebagai User (palah) dan Admin (admin)" -ForegroundColor Yellow
$userLogin = Invoke-Api -Method "POST" -Path "/api/auth/login" -Body '{"username":"palah","password":"user123"}'
$userToken = $userLogin.Body.access_token
Write-Host "User Login Status: $($userLogin.Status) | Role: $($userLogin.Body.role)"

$adminLogin = Invoke-Api -Method "POST" -Path "/api/auth/login" -Body '{"username":"admin","password":"admin123"}'
$adminToken = $adminLogin.Body.access_token
Write-Host "Admin Login Status: $($adminLogin.Status) | Role: $($adminLogin.Body.role)"

# 4. Authorization - RBAC
Write-Host "`n[4] Authorization (RBAC)" -ForegroundColor Yellow
$userCreateProd = Invoke-Api -Method "POST" -Path "/api/products" `
    -Headers @{ Authorization = "Bearer $userToken" } `
    -Body '{"name":"Access Point","price":500000,"stock":10}'
Write-Host "User coba POST /api/products (expect 403): Status=$($userCreateProd.Status)"

$adminCreateProd = Invoke-Api -Method "POST" -Path "/api/products" `
    -Headers @{ Authorization = "Bearer $adminToken" } `
    -Body '{"name":"Access Point Pro","price":750000,"stock":15}'
Write-Host "Admin coba POST /api/products (expect 201): Status=$($adminCreateProd.Status) | ServedBy=$($adminCreateProd.Body.served_by)"

# 5. Request Validation
Write-Host "`n[5] Request Validation - Payload tidak valid (expect 400)" -ForegroundColor Yellow
$badReq = Invoke-Api -Method "POST" -Path "/api/products" `
    -Headers @{ Authorization = "Bearer $adminToken" } `
    -Body '{"name":"A","price":-100,"stock":"abc"}'
Write-Host "Status: $($badReq.Status) | Body: $($badReq.Raw)"

# 6. Load Balancing (Reverse Proxy ke product-service-1 & product-service-2)
Start-Sleep -Seconds 1
Write-Host "`n[6] Load Balancing - 6x GET /api/products" -ForegroundColor Yellow
for ($i = 1; $i -le 6; $i++) {
    $lb = Invoke-Api -Method "GET" -Path "/api/products" -Headers @{ Authorization = "Bearer $userToken" }
    Write-Host "  Request #$i -> Status=$($lb.Status) | ServedBy=$($lb.Body.served_by)"
}

# 7. Health Check & Failover (Simulasi product-service-1 DOWN)
Start-Sleep -Seconds 1
Write-Host "`n[7] Health Check - Simulasi product-service-1 DOWN" -ForegroundColor Yellow
Invoke-Api -Method "POST" -Path "/demo/product-1/down" | Out-Null
Write-Host "product-service-1 dimatikan. Mengirim 4 request (otomatis failover ke product-service-2)..."
for ($i = 1; $i -le 4; $i++) {
    $hc = Invoke-Api -Method "GET" -Path "/api/products" -Headers @{ Authorization = "Bearer $userToken" }
    Write-Host "  Request #$i -> Status=$($hc.Status) | ServedBy=$($hc.Body.served_by)"
}

# 8. Circuit Breaker (Matikan kedua instance -> 3x gagal -> Circuit OPEN)
Start-Sleep -Seconds 1
Write-Host "`n[8] Circuit Breaker - Kedua instance DOWN (expect OPEN setelah 3x gagal)" -ForegroundColor Yellow
Invoke-Api -Method "POST" -Path "/demo/product-2/down" | Out-Null
for ($i = 1; $i -le 5; $i++) {
    $cb = Invoke-Api -Method "GET" -Path "/api/products" -Headers @{ Authorization = "Bearer $userToken" }
    Write-Host "  Request #$i -> Status=$($cb.Status) | Circuit=$($cb.Body.circuit_breaker) | Error=$($cb.Body.error)"
}
$cbStatus = Invoke-Api -Method "GET" -Path "/gateway/circuit-breaker"
Write-Host "Status Circuit Breaker: $($cbStatus.Raw)"

# Pulihkan layanan
Write-Host "`nMemulihkan product-service-1 dan product-service-2..." -ForegroundColor Cyan
Invoke-Api -Method "POST" -Path "/demo/product-1/up" | Out-Null
Invoke-Api -Method "POST" -Path "/demo/product-2/up" | Out-Null

# 9. Rate Limiter (Kirim burst cepat > batas -> 429)
Start-Sleep -Seconds 1
Write-Host "`n[9] Rate Limiter - Burst 25 request cepat ke /api/orders (expect beberapa 429)" -ForegroundColor Yellow
$count200 = 0
$count429 = 0
for ($i = 1; $i -le 25; $i++) {
    $rl = Invoke-Api -Method "GET" -Path "/api/orders" -Headers @{ Authorization = "Bearer $userToken" }
    if ($rl.Status -eq 200) { $count200++ }
    elseif ($rl.Status -eq 429) { $count429++ }
}
Write-Host "Hasil Burst 25 Request: 200 OK = $count200 | 429 Too Many Requests = $count429"

# 10. Logging
Write-Host "`n[10] Structured JSON Logging (5 baris terakhir dari ./logs/access.log)" -ForegroundColor Yellow
if (Test-Path ".\logs\access.log") {
    Get-Content ".\logs\access.log" -Tail 5
} else {
    Write-Host "Log file ./logs/access.log belum ditemukan (cek: docker logs dabd-api-gateway)."
}

Write-Host "`n=====================================================" -ForegroundColor Cyan
Write-Host "  PENGUJIAN SELESAI" -ForegroundColor Cyan
Write-Host "=====================================================" -ForegroundColor Cyan
