// Import libraries
import { existsSync, readFileSync } from "node:fs";
import { Agent } from "node:https";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// Read a certificate from the project root and fail when missing
function read_certificate(name) {
	const path = fileURLToPath(new URL(`../${name}`, import.meta.url));
	if (!existsSync(path)) {
		throw new Error(`Missing ${name} in the project folder. README.md explains how to copy it`);
	}
	return readFileSync(path);
}

// Dev server settings for npm run dev with HTTPS and an API proxy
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

	// The build skips the certificates and only serve reads them
	server: command === "serve" ? development_server() : undefined,
}));
