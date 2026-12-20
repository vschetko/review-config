# The reviewer's model container (PLAN §10): node + the pinned Claude Code CLI, nothing else.
# Base image pinned by digest; the CLI and its platform package pinned by integrity in package-lock.json.
FROM node:22-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e
WORKDIR /opt/crv
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund && npm cache clean --force && ./node_modules/.bin/claude --version
ENV PATH=/opt/crv/node_modules/.bin:/usr/local/bin:/usr/bin:/bin
USER 1000:1000
