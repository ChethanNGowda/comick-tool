import { CatalogPage } from "../../components/catalog-page";

export default function Page() {
  return <CatalogPage title="Comics & Webtoons"
    description="Browse western comic series, webtoons, graphic novels and alternate editions in your local catalog."
    endpoint="catalog" filter="comic,western_comic,webtoon,graphic_novel,comic_series" createType="series"/>;
}
