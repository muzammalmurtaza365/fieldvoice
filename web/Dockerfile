FROM node:26.13.1-slim AS dev
WORKDIR /app
RUN chown node:node /app
USER node
COPY --chown=node:node package.json package-lock.json ./
RUN --mount=type=cache,target=/home/node/.npm,uid=1000,gid=1000 npm ci --no-audit --no-fund
COPY --chown=node:node . .
CMD ["npm", "run", "dev"]

FROM dev AS build
RUN npm run build

# Production image: static files only.
FROM nginx:1.30.9-alpine AS runtime
ARG APP_VERSION
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
RUN echo "$APP_VERSION" > /usr/share/nginx/html/release.txt
