# Development image. The production image arrives with blue/green in phase 1.
FROM node:26.13.1-slim
WORKDIR /app
RUN chown node:node /app
USER node
COPY --chown=node:node package.json package-lock.json ./
RUN --mount=type=cache,target=/home/node/.npm,uid=1000,gid=1000 npm ci --no-audit --no-fund
COPY --chown=node:node . .
CMD ["npm", "run", "dev"]
