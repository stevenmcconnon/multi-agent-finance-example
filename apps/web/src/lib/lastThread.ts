// The id of the last question thread this browser asked in, so the home page's engineering row can link its replay.
const KEY = "hr-last-thread";

export const rememberThread = (id: string) => {
  try {
    localStorage.setItem(KEY, id);
  } catch {
    // no storage (private mode): the home page simply offers no replay link
  }
};

export const lastThread = () => {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
};
