FROM node:24-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f

# Set working directory, owned by the image's unprivileged `node` user (uid 1000): the Vite dev
# server writes its dependency cache (node_modules/.vite) and the PWA dev service worker (dev-dist)
WORKDIR /app
RUN chown node:node /app
USER node

# Copy package files
COPY --chown=node:node package.json package-lock.json ./

# Install dependencies
RUN npm ci

# Copy project files
COPY --chown=node:node . .

# Vite serves on 3080 (vite.config.js) and proxies /api, /uploads and /image-proxy to
# VITE_BACKEND_URL, read at start-up
EXPOSE 3080

# Start development server
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
