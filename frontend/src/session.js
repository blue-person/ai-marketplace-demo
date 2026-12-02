// Import libraries
import { reactive } from "vue";

// Import modules
import { api } from "./api";

// Read the saved user and return null when the saved data is broken
function read_stored_user() {
	try {
		return JSON.parse(localStorage.getItem("user"));
	} catch {
		return null;
	}
}

// Current user and its saved copy in localStorage
export const session = reactive({
	user: read_stored_user(),

	// Store the user in memory and in localStorage
	start(user) {
		this.user = user;
		localStorage.setItem("user", JSON.stringify(user));
	},

	// Remove the user from memory and localStorage
	forget() {
		this.user = null;
		localStorage.removeItem("user");
	},

	// Ask the backend if the stored session still works
	async refresh() {
		if (!this.user) return;
		await api("/auth/me")
			.then((data) => this.start(data.user))
			.catch(() => {});
	},

	// Ask the backend to end the session and clear the local copy
	async sign_out() {
		await api("/auth/logout", { method: "POST" }).catch(() => {});
		this.user = null;
		localStorage.removeItem("user");
	},

	// The cookie is HttpOnly so the page only knows the saved user
	is_active() {
		return this.user !== null;
	},
});
