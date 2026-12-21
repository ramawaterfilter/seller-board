# RCI web image: Vite build, served by Caddy on port 80 (plain HTTP, internal only).
# TLS and the public hostname are handled by the edge Caddy (docs/runbooks/server-wsl.md).
# Build from the repository root: docker build -f deploy/web.Dockerfile -t rci-web .
FROM node:22-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
# Address for the header Feedback button (empty hides the button).
ARG VITE_FEEDBACK_EMAIL=
ENV VITE_FEEDBACK_EMAIL=$VITE_FEEDBACK_EMAIL
RUN npm run build

FROM caddy:2-alpine
COPY deploy/Caddyfile.web /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv
