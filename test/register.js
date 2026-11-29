// Lets `node --test` import releases.txt as a string, as wrangler's Text rule does.
import { register } from "node:module";

register("./txt-loader.js", import.meta.url);
