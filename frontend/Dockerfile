# syntax=docker/dockerfile:1

# --- Build stage ---
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Public, build-time value (baked into the bundle). Empty = same origin as the dashboard.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

# --- Runtime stage ---
FROM nginx:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY security-headers.conf /etc/nginx/security-headers.conf
# The Content-Security-Policy must name the API's origin (nothing extra when same-origin).
ARG VITE_API_BASE_URL=""
RUN origin="$(printf '%s' "$VITE_API_BASE_URL" | sed -nE 's#^(https?://[A-Za-z0-9._:-]+|https?://\[[0-9A-Fa-f:]+\](:[0-9]+)?).*#\1#p')" \
 && sed -i "s#__API_ORIGIN__#${origin}#" /etc/nginx/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
