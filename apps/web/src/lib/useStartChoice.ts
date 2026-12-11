// The entity and month a person is choosing for a new close, and the API's menu of choices (re-read on request). It starts nothing and validates nothing.
import { useEffect, useState } from "react";
import { getPeriods, getToken } from "./api";
import { DEFAULT_PERIOD, pickEntity, pickPeriod } from "./periods";
import type { PeriodMenu } from "./schemas/index.ts";

/** menu: undefined while loading, null when the API has no menu (the form then takes typed text). `custom` = a generated month is chosen. */
export function useStartChoice() {
  const [menu, setMenu] = useState<PeriodMenu | null | undefined>();
  const [entity, setEntity] = useState("acme-us");
  const [period, setPeriod] = useState(DEFAULT_PERIOD);
  const [custom, setCustom] = useState(false);

  useEffect(() => {
    if (!getToken()) return;
    let live = true;
    void getPeriods().then((m) => {
      if (!live) return;
      setMenu(m);
      if (m) {
        const e = pickEntity(m, "acme-us");
        setEntity(e);
        setPeriod(pickPeriod(m.entities.find((x) => x.entity === e)?.periods ?? []));
      }
    });
    return () => void (live = false);
  }, []);
  /** Re-reads the menu after a close starts or is decided, so each month's state is current; the choice is kept. */
  const reload = () => void getPeriods().then((m) => m && setMenu(m));

  const chooseEntity = (e: string) => {
    setEntity(e);
    setCustom(false);
    if (menu) setPeriod(pickPeriod(menu.entities.find((x) => x.entity === e)?.periods ?? []));
  };
  return { menu, entity, period, custom, setPeriod, setCustom, setEntity: chooseEntity, reload };
}
