# Stage 1: build the SPA
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# Stage 2: nginx
FROM nginx/nginx-unprivileged:1.30-alpine

# The image lets its user change the configuration, so root takes it back
USER root
RUN chown -R root:root /etc/nginx

COPY --chmod=644 nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build --chmod=755 /app/dist /usr/share/nginx/html

# The master and the workers run as this user, which certs/make-certs.sh makes the owner of the key of the web server
USER 101
EXPOSE 8443
