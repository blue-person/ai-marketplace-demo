# Stage one builds the SPA
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# Stage two serves the build with nginx
FROM nginx/nginx-unprivileged:1.30-alpine

# Root owns the nginx config so the server user cannot change it
USER root
RUN chown -R root:root /etc/nginx

COPY --chmod=644 nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build --chmod=755 /app/dist /usr/share/nginx/html

# nginx runs as this user that owns the web server key
USER 101
EXPOSE 8443
