/** The page's whole markup as text (attributes included), for "this never appears" checks. */
export function pageMarkup(): string {
  return new XMLSerializer().serializeToString(document.body);
}
