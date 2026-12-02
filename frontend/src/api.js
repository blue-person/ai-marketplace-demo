// Minimal client for the backend. All routes are relative (/api/...).

export class ApiError extends Error {
	constructor(message, status, title = "") {
		super(message);
		this.status = status;
		this.title = title;
	}
}

export const hooks = { unauthorized: () => {} };

export async function api(path, { method = "GET", body, headers = {} } = {}) {
	const options = {
		method,
		credentials: "include",
		headers: { Accept: "application/json", "X-Requested-With": "fetch", ...headers },
	};
	if (method !== "GET") {
		options.headers["Content-Type"] = "application/json";
		options.body = JSON.stringify(body ?? {});
	}
	const response = await fetch(`/api${path}`, options);
	const data = await response.json().catch(() => ({}));
	if (response.status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/logout")) {
		await hooks.unauthorized();
	}
	if (!response.ok) {
		throw new ApiError(data.error || `Error ${response.status}`, response.status, data.title);
	}
	return data;
}
