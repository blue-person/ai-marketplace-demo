import "bootstrap/dist/css/bootstrap.min.css";
import { createApp } from "vue";
import App from "./App.vue";
import router from "./router";
import { hooks } from "./api";
import { session } from "./session";

hooks.unauthorized = () => {
	if (!session.user) return;
	session.forget();
	// The caller waits for this navigation, so a view mounted afterwards cannot cancel it
	return router.push({ name: "login", query: { expired: "1" } });
};

const app = createApp(App).use(router);

// Check the stored session before the first screen, so an ended session does not show its menu
session.refresh().then(() => app.mount("#app"));
