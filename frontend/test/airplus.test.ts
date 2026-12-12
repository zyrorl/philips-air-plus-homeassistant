import { expect, fixture as mount } from "@open-wc/testing";
import "../src/index";
import { resolve } from "../src/discovery";
import type { HomeAssistant, HassEntity, RegistryEntity } from "../src/types";
import type { PhilipsAirPurifierPurifierCard } from "../src/cards/purifier-card";

// Entities as the philips_airplus integration creates them for a Series 3000i.
function airplus(preset = "Auto", percentage: number | null = null) {
  const calls: { domain: string; service: string; data: Record<string, unknown> }[] = [];
  const states: Record<string, HassEntity> = {};
  const entities: Record<string, RegistryEntity> = {};
  const add = (id: string, key: string | undefined, state: string, attributes: Record<string, unknown> = {}) => {
    states[id] = { entity_id: id, state, attributes: { friendly_name: key ?? id, ...attributes } };
    entities[id] = { entity_id: id, device_id: "living", platform: "philips_airplus", translation_key: key };
  };
  add("fan.living_room", undefined, "on", {
    preset_mode: preset,
    preset_modes: ["Auto", "Sleep", "Speed 1", "Speed 2", "Turbo"],
    percentage,
    percentage_step: 100 / 3,
    speed_names: ["Speed 1", "Speed 2", "Turbo"],
    supported_features: 57,
  });
  add("sensor.living_room_pm2_5", "pm25", "5", { device_class: "pm25", unit_of_measurement: "µg/m³" });
  add("sensor.living_room_allergen_index", "allergen_index", "2");
  add("sensor.living_room_gas_index", "gas_index", "1");
  add("sensor.living_room_filter_cleaning", "filter_clean_percentage", "5", { unit_of_measurement: "%" });
  add("sensor.living_room_filter_replacement", "filter_replace_percentage", "72", { unit_of_measurement: "%" });
  add("sensor.living_room_filter_replacement_hours", "filter_replace_hours_remaining", "3456", {
    unit_of_measurement: "h",
  });
  add("switch.living_room_led_light", "led", "on");
  add("switch.living_room_child_lock", "child_lock", "off");
  const hass: HomeAssistant = {
    states,
    entities,
    devices: { living: { id: "living", name: "Living room", model: "Philips Series 3000i (AC3033/74)" } },
    locale: { language: "en" },
    formatEntityState: (e, state = e.state) =>
      `${state}${e.attributes.unit_of_measurement ? ` ${e.attributes.unit_of_measurement}` : ""}`,
    callService: async (domain, service, data) => {
      calls.push({ domain, service, data });
    },
  };
  return { hass, calls };
}

async function purifierCard(preset?: string, percentage?: number | null) {
  const f = airplus(preset, percentage);
  const element = document.createElement("philips-airplus-purifier-card") as PhilipsAirPurifierPurifierCard;
  element.setConfig({ type: "custom:philips-airplus-purifier-card", device_id: "living" });
  element.hass = f.hass;
  await mount(element);
  await element.updateComplete;
  return { ...f, element, root: element.shadowRoot! };
}

describe("Philips Air+ entities", () => {
  it("finds the Air+ sensors, filters and LED switch", () => {
    const { hass } = airplus();
    const ids = (role: Parameters<typeof resolve>[2]) =>
      resolve(hass, { type: "x", device_id: "living" }, role).map((c) => c.id);
    expect(ids("air")).to.have.members([
      "sensor.living_room_pm2_5",
      "sensor.living_room_allergen_index",
      "sensor.living_room_gas_index",
    ]);
    expect(ids("filter")).to.have.members([
      "sensor.living_room_filter_cleaning",
      "sensor.living_room_filter_replacement",
    ]);
    expect(ids("light")).deep.eq(["switch.living_room_led_light"]);
    expect(ids("lock")).deep.eq(["switch.living_room_child_lock"]);
  });

  it("names speed steps after the purifier's presets and writes their percentage", async () => {
    const { element, root, calls } = await purifierCard("Speed 2", 200 / 3);
    const speed = root.querySelector('[aria-label^="Fan speed"]') as HTMLButtonElement;
    expect(speed.textContent).contains("Speed 2");
    speed.click();
    await element.updateComplete;
    const dialog = root.querySelector("dialog")!;
    const labels = [...dialog.querySelectorAll(".choice")].map((b) => b.textContent?.trim());
    expect(labels).deep.eq(["Auto", "Speed 1", "Speed 2", "Turbo"]);
    [...dialog.querySelectorAll<HTMLButtonElement>(".choice")].find((b) => b.textContent?.trim() === "Turbo")!.click();
    await element.updateComplete;
    (dialog.querySelector(".apply") as HTMLButtonElement).click();
    await new Promise((r) => setTimeout(r));
    expect(calls.at(-1)).deep.eq({
      domain: "fan",
      service: "set_percentage",
      data: { entity_id: "fan.living_room", percentage: 100 },
    });
  });

  it("shows Sleep, not Auto, when the speed is the purifier's own choice", async () => {
    const { root } = await purifierCard("Sleep", null);
    expect((root.querySelector('[aria-label^="Fan speed"]') as HTMLElement).textContent).contains("Sleep");
  });

  it("selects the capitalised Auto preset", async () => {
    const { element, root, calls } = await purifierCard("Turbo", 100);
    (root.querySelector('[aria-label^="Fan speed"]') as HTMLButtonElement).click();
    await element.updateComplete;
    const dialog = root.querySelector("dialog")!;
    [...dialog.querySelectorAll<HTMLButtonElement>(".choice")].find((b) => b.textContent?.trim() === "Auto")!.click();
    await element.updateComplete;
    (dialog.querySelector(".apply") as HTMLButtonElement).click();
    await new Promise((r) => setTimeout(r));
    expect(calls.at(-1)?.data).deep.eq({ entity_id: "fan.living_room", preset_mode: "Auto" });
  });

  it("toggles the LED switch from the display light tile", async () => {
    const { element, root, calls } = await purifierCard();
    (root.querySelector('[aria-label^="Display light"]') as HTMLButtonElement).click();
    await element.updateComplete;
    await new Promise((r) => setTimeout(r));
    expect(calls.at(-1)).deep.eq({
      domain: "switch",
      service: "turn_off",
      data: { entity_id: "switch.living_room_led_light" },
    });
  });
});
