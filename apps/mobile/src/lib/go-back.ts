import { router, type Href } from 'expo-router';

/** Close this page. After a refresh or a direct link there's nothing to go back to, so open `fallback` instead. */
export function goBack(fallback: Href) {
  if (router.canGoBack()) router.back();
  else router.replace(fallback);
}

/** Close this page and open another one. */
export function leaveFor(href: Href) {
  if (router.canGoBack()) {
    router.back();
    router.navigate(href);
  } else {
    router.replace(href);
  }
}
