// Whether the voice connection is alive, which the transport does not say. It waits five
// seconds after a drop and then swaps in a new connection: that ends the server's session,
// and with no network the new one neither connects nor fails. So the page gives up just
// before that, and starts a session of its own when it can.
export const CONNECT_SECONDS = 15; // for a connection to be made
export const LOST_SECONDS = 4; // for a dropped one to come back by itself: less than those five

/** Follow a connection that was made: `changed(up)` at each change, `lost()` once it is gone. */
export function watchLink(pc, { changed, lost }) {
  let timer = null;
  const look = () => {
    clearTimeout(timer);
    const state = pc.connectionState;
    changed(state === "connected");
    if (state === "connected") return;
    timer = setTimeout(() => {
      stop();
      lost();
    }, state === "disconnected" ? LOST_SECONDS * 1000 : 0);
  };
  const stop = () => {
    clearTimeout(timer);
    pc.removeEventListener("connectionstatechange", look);
  };
  pc.addEventListener("connectionstatechange", look);
  return stop;
}
