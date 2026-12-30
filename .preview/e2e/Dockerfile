# Preview smoke tests (not an app image). Playwright 1.63.0, the version on the preview server, so its
# Chromium is already there.
FROM mcr.microsoft.com/playwright:v1.63.0-noble@sha256:eff16c30e6f3f4af0a03fa4b706120d5e9b0891c344a27d64559aff5900a4a27

WORKDIR /e2e
RUN chown pwuser:pwuser /e2e
USER pwuser
COPY --chown=pwuser:pwuser package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --chown=pwuser:pwuser playwright.config.js ./
COPY --chown=pwuser:pwuser tests ./tests

CMD ["npx", "playwright", "test"]
