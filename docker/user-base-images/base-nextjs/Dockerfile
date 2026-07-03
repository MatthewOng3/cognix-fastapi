FROM node:20-alpine

WORKDIR /app

# Install system dependencies
RUN apk add --no-cache git curl

# Copy package.json and install ALL dependencies
COPY package.json package-lock.json* ./
RUN npm install

# Copy config files
COPY next.config.ts ./
COPY postcss.config.mjs ./
COPY tsconfig.json ./
COPY eslint.config.mjs ./

# Copy the ENTIRE template repo source code
COPY src ./src
COPY public ./public

EXPOSE 3000

# Run in dev mode
CMD ["npm", "run", "dev"]