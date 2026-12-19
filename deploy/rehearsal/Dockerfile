# The real production image plus a small test app, as release 1 to 6.
ARG BASE
FROM ${BASE}
ARG RELEASE
ARG APP_VERSION
COPY app /app/rehearsal
USER 0
RUN cd rehearsal/migrations && for f in r*.py; do \
      [ "$(echo "$f" | cut -c2)" -le "$RELEASE" ] && mv "$f" "${f#r?_}" || rm "$f"; done
USER app
ENV RELEASE=${RELEASE} APP_VERSION=${APP_VERSION} DJANGO_SETTINGS_MODULE=rehearsal.settings
