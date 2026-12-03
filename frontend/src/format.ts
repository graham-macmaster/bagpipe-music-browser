/** "retreat_march" -> "Retreat march" */
export function typeName(type: string): string {
  const words = type.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const bookName = (book: { title: string; volume: string | null }) =>
  book.volume && !book.title.toLowerCase().includes("vol")
    ? `${book.title} Vol. ${book.volume}`
    : book.title;
