# NETRA's gateway (docs/GATEWAY.md). One image for every company; the settings come from outside:
#   docker run -d --env-file sites/my-company.env -p 80:80 ... netra-gateway   (the whole command is in the guide)
FROM nginx:stable
RUN rm /etc/nginx/conf.d/default.conf && mkdir -p /etc/nginx/site.d
COPY nginx.conf /etc/nginx/nginx.conf
COPY site.conf.template /etc/nginx/templates/site.conf.template
COPY netra.js /etc/nginx/netra/netra.js
COPY --chmod=755 10-settings.sh /docker-entrypoint.d/10-settings.sh

# What a site doesn't set. sites/example.env explains each one.
ENV SIGN_IN_PATH= \
    SIGN_IN_ACCOUNT=email,username,user \
    SIGN_IN_OK=200,302,303 \
    NEVER_TOUCH= \
    TRUSTED_PROXIES= \
    SLOW_RATE=30r/m \
    NETRA_URL= \
    NETRA_EVERY=2s \
    LOG_MAX_MB=100 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    NGINX_ENTRYPOINT_QUIET_LOGS=1 \
    NGINX_ENVSUBST_FILTER=^(SITE|SLOW_RATE|NETRA_EVERY|NGINX_LOCAL)

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s CMD ["curl", "-fsS", "-o", "/dev/null", "http://127.0.0.1:8099/health"]
