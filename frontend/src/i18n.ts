export type Language = "en" | "pl";

const messages = {
  en: {
    title: "Air quality in Poland",
    subtitle: "Measurements, history, and a spatial estimate between monitoring stations.",
    map: "Map",
    performance: "Model performance",
    methodology: "Methodology",
    search: "Search station or city",
    measured: "Measured at a monitoring station",
    estimated: "Estimated concentration — not a direct measurement",
    selectStation: "Select a station on the map to see its readings.",
    noData: "No current data",
    stale: "stale",
    confidence: "confidence",
    sensors: "sensors used",
    nearest: "nearest sensor",
    source: "Source: Chief Inspectorate of Environmental Protection (GIOŚ)",
    methodText:
      "The coloured surface starts with inverse distance weighting (IDW). A pollutant-specific neural network may correct it only after it outperforms IDW on unseen stations and later measurements.",
    privacy: "No accounts. Theme, language, and recent choices stay in this browser.",
    dark: "Dark",
    light: "Light",
    loading: "Loading…",
  },
  pl: {
    title: "Jakość powietrza w Polsce",
    subtitle: "Pomiary, historia i przestrzenna estymacja pomiędzy stacjami.",
    map: "Mapa",
    performance: "Jakość modeli",
    methodology: "Metodologia",
    search: "Wyszukaj stację lub miasto",
    measured: "Pomiar ze stacji monitoringu",
    estimated: "Estymowane stężenie — nie jest bezpośrednim pomiarem",
    selectStation: "Wybierz stację na mapie, aby zobaczyć jej pomiary.",
    noData: "Brak aktualnych danych",
    stale: "nieaktualny",
    confidence: "pewność",
    sensors: "użyte sensory",
    nearest: "najbliższy sensor",
    source: "Źródło: Główny Inspektorat Ochrony Środowiska (GIOŚ)",
    methodText:
      "Kolorowana powierzchnia rozpoczyna od ważenia odwrotnością odległości (IDW). Osobny model neuronowy danego zanieczyszczenia może ją skorygować dopiero po pokonaniu IDW na niewidzianych stacjach i późniejszych pomiarach.",
    privacy: "Brak kont. Motyw, język i ostatnie wybory pozostają w tej przeglądarce.",
    dark: "Ciemny",
    light: "Jasny",
    loading: "Ładowanie…",
  },
} as const;

export const translate = (language: Language) => messages[language];

