FROM node:22-alpine AS build
WORKDIR /app
COPY dashboard/ .
RUN npm install && npm run build
FROM nginx:1.27
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /srv/dashboard
COPY widget.js /srv/widget/widget.js
