#!/bin/sh
set -e

REGISTRY_URL="${REGISTRY_URL:-http://service-registry:8500}"
UPSTREAMS_FILE="/etc/nginx/conf.d/upstreams.conf"

# Create initial fallback upstreams.conf if not present
if [ ! -f "$UPSTREAMS_FILE" ]; then
cat << 'EOF' > "$UPSTREAMS_FILE"
upstream auth_upstream {
    least_conn;
    server auth-service:4000 max_fails=2 fail_timeout=10s;
    keepalive 16;
}

upstream product_upstream {
    least_conn;
    server product-service-1:5001 max_fails=2 fail_timeout=10s;
    server product-service-2:5002 max_fails=2 fail_timeout=10s;
    keepalive 16;
}

upstream order_upstream {
    least_conn;
    server order-service:5003 max_fails=2 fail_timeout=10s;
    keepalive 16;
}
EOF
fi

# Background Service Discovery sync loop:
# Polls service-registry for healthy instances and hot-reloads NGINX when topology changes.
(
    sleep 4
    while true; do
        TMP_FILE="/tmp/upstreams.conf.new"
        if wget -q -T 2 -O "$TMP_FILE" "${REGISTRY_URL}/upstreams.conf"; then
            if [ -s "$TMP_FILE" ] && ! cmp -s "$TMP_FILE" "$UPSTREAMS_FILE"; then
                cp "$TMP_FILE" "$UPSTREAMS_FILE"
                if nginx -t >/dev/null 2>&1; then
                    nginx -s reload >/dev/null 2>&1 || true
                    echo "[discovery-sync] Updated upstreams.conf and reloaded NGINX"
                fi
            fi
        fi
        sleep 5
    done
) &

echo "[api-gateway] Starting NGINX API Gateway..."
exec nginx -g "daemon off;"
