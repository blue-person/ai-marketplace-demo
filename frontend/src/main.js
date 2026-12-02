// Import libraries
import "bootstrap/dist/css/bootstrap.min.css";
import { createApp } from "vue";

// Import modules
import App from "./App.vue";
import router from "./router";
import { hooks } from "./api";
import { session } from "./session";

// Send expired sessions to the login page
hooks.unauthorized = () => {
	if (!session.user) return;
	session.forget();

	// Wait for the navigation so a later view cannot cancel it
	return router.push({ name: "login", query: { expired: "1" } });
};

// App instance with the router installed
const app = createApp(App).use(router);

// Check the stored session before the first screen
session.refresh().then(() => app.mount("#app"));
