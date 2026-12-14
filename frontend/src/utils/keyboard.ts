/**
 * Keyboard & IME composition utilities for safe Enter-to-submit handling across
 * React synthetic events, native DOM KeyboardEvents, and minimal unit-test mocks.
 */

export interface KeyboardComposingLikeEvent {
  isComposing?: boolean;
  keyCode?: number;
  nativeEvent?: {
    isComposing?: boolean;
    keyCode?: number;
  };
}

/**
 * Return true when an IME composition session is active (including WebKit/Safari's
 * out-of-order `compositionend` delivery, which still reports `keyCode === 229`).
 */
export function isImeComposing(event: KeyboardComposingLikeEvent): boolean {
  return Boolean(
    event.isComposing ||
      event.nativeEvent?.isComposing ||
      event.keyCode === 229 ||
      event.nativeEvent?.keyCode === 229
  );
}
