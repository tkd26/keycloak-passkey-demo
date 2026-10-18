# Debian is used because mod_auth_openidc is packaged there
# (libapache2-mod-auth-openidc); the official httpd images do not ship it.
FROM debian:trixie-slim

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       apache2 libapache2-mod-auth-openidc ca-certificates \
    && a2enmod ssl proxy proxy_http headers auth_openidc \
    && a2dissite 000-default \
    && echo "ServerName example.com" > /etc/apache2/conf-available/servername.conf \
    && a2enconf servername \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /dev/stdout /var/log/apache2/access.log \
    && ln -sf /dev/stderr /var/log/apache2/error.log \
    && ln -sf /dev/stdout /var/log/apache2/other_vhosts_access.log

# The TLS certificate is mounted at /etc/apache2/ssl (see docker-compose.yml and gen-certs.sh).

COPY keycloak-proxy.conf /etc/apache2/sites-available/keycloak-proxy.conf
RUN a2ensite keycloak-proxy

EXPOSE 80 443
CMD ["apache2ctl", "-D", "FOREGROUND"]
