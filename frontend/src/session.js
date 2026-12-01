// Session state in the browser. It is stored in localStorage so it
// survives a page reload.
import { reactive } from "vue";
import { api } from "./api";

function read_stored_user() {
	try {
		return JSON.parse(localStorage.getItem("user"));
	} catch {
		return null;
	}
}

export const session = reactive({
	user: read_stored_user(),

	start(user) {
		this.user = user;
		localStorage.setItem("user", JSON.stringify(user));
	},

	forget() {
		this.user = null;
		localStorage.removeItem("user");
	},

	// Only the backend knows if the stored session still works, and a 401 is handled by the hook of the API client
	async refresh() {
		if (!this.user) return;
		await api("/auth/me")
			.then((data) => this.start(data.user))
			.catch(() => {});
	},

	async sign_out() {
		await api("/auth/logout", { method: "POST" }).catch(() => {});
		this.user = null;
		localStorage.removeItem("user");
	},

	// The session cookie is HttpOnly, so the page only knows the user it stored
	is_active() {
		return this.user !== null;
	},
});
