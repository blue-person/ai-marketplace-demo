import { existsSync, readFileSync } from "node:fs";
import { Agent } from "node:https";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// Read a certificate file from the root of the project and stop when it is missing
function read_certificate(name) {
	const path = fileURLToPath(new URL(`../${name}`, import.meta.url));
	if (!existsSync(path)) {
		throw new Error(`Missing ${name} in the project folder. README.md explains how to copy it`);
	}
	return readFileSync(path);
}

// Only for "npm run dev": serves HTTPS and proxies /api to the application started with Docker
function development_server() {
	return {
		https: { cert: read_certificate("dev-cert.pem"), key: read_certificate("dev-key.pem") },
		// The proxy trusts only the certificate authority of the project
		proxy: {
			"/api": { target: "https://localhost:8443", agent: new Agent({ ca: read_certificate("ca.pem") }) },
		},
	};
}

export default defineConfig(({ command }) => ({
	plugins: [vue()],
	resolve: {
		alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
	},
	// The build needs no certificate, so the files are read only to serve
	server: command === "serve" ? development_server() : undefined,
}));
