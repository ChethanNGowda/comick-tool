import { CatalogPage } from "../../components/catalog-page";
export default function Page(){ return <CatalogPage title="Local Metadata Gaps" description="Local catalog records with missing titles, episode runtimes or chapter page counts. This report does not infer provider-side missing episodes or chapters." endpoint="catalog/completeness"/>; }
