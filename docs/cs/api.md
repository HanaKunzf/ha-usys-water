# Chování portálu: VAK Beroun (InternetUSYS)

[English](../api.md)

Zdroj: jeden záznam z prohlížeče, 26. prosince 2026. Všechny hodnoty níže jsou vymyšlené.
**Ověřeno** = je v záznamu. **Nevíme** = nevyzkoušeno, nespoléhat na to.

## Protokol

ASP.NET WebForms, žádné JSON API. Každý krok je odeslání formuláře (POST), které vrací
skrytý stav z předchozí stránky (`__VIEWSTATE`, `__EVENTVALIDATION`, `__PREVIOUSPAGE`, ...).
Prohlížeč posílá hlavičky `X-MicrosoftAjax` a `X-Requested-With` a pole `__ASYNCPOST=true`
a `ToolkitScriptManager1`. Odpovědí je takzvaná „delta“: buď přesměrování

    1|#||4|28|pageRedirect||%2fConsumptionPlaceList.aspx|

nebo na stránkách s daty aktualizované části stránky včetně nových skrytých polí.

## Kroky (ověřeno)

| # | Požadavek | Událost | Výsledek |
|---|---|---|---|
| 1 | GET `/` | | Přihlašovací formulář, cookie relace |
| 2 | POST `/Default.aspx` | `...LoginDialog1$edEmail`, `edPassword`, `btnLogin` | Přesměrování na `/ConsumptionPlaceList.aspx` |
| 3 | POST `/ConsumptionPlaceList.aspx` | cíl `...gvConsumptionPlaces`, argument `Show$0` | Přesměrování na `/UserData/MainInfo.aspx` |
| 4 | POST `/UserData/MainInfo.aspx` | cíl `...MainMenu1$btnProfileGraph` | Přesměrování na `/Userdata/ProfileGraph.aspx` |
| 5 | POST `/Userdata/ProfileGraph.aspx` | cíl `...GraphFilter1$edGraphLength` nebo `edViewType` | Data grafu |
| 6 | stejná stránka | cíl `...MainMenu1$btnProfileData` | Přesměrování na `/Userdata/ProfileData.aspx` |

Pole `captchaToken` a `crs` se odeslala prázdná a přihlášení prošlo. Žádný skript reCAPTCHA
se nenačetl.

**Stránka MainInfo.aspx obsahuje osobní údaje**, včetně jména a data narození. Nikdy ji
nezapisovat do logu, neukládat a nezahrnovat do diagnostiky.

Seznam odběrných míst může mít pro jedno místo více řádků, jeden pro každou účetní verzi
smlouvy. Při zkoušce na skutečném
portálu vedly dva řádky ke stejnému vodoměru.

**Ověřeno i mimo prohlížeč:** `tools/portal_probe.py` (běžné HTTPS, vlastní User-Agent) se
26. prosince 2026 přihlásil a data načetl. Po novém přihlášení vrátila stránka ProfileData
jeden měsíc bez změny filtru.

Seznam odběrných míst lze ve stejné relaci znovu otevřít běžným GET, takže druhé čtení hned
po prvním nevyžaduje nové přihlášení.

## Filtry

- `edMeteringPoint`: vodoměr
- `edGraphLength`: `W` týden, `M` měsíc, `Y` rok, `U` jiné (vlastní období, není v záznamu)
- `edViewType` (jen ProfileGraph): `H` po hodinách, `D` po dnech, `W` po týdnech

## Data

Obě stránky obsahují graf DevExpress. Jeho `storeData` je pole JSON zakódované v base64
a obsahuje data ve tvaru JavaScriptu (měsíce se číslují od 0). Celé období přijde v jedné
odpovědi, stránkovaná HTML tabulka není potřeba.

ProfileGraph, spotřeba:

    {"COL_ID":"1","GRAPH_ID":1,"COL_CDAT":new Date(2026,11,1,8,0,0),"COL_CONS":0.017,"COL_WD":0.017,"COL_WND":null,...}

ProfileData, stav vodoměru. Klíčem hodnoty je název vodoměru:

    {"COL_ID":"1","COL_CDAT":new Date(2026,11,1,8,0,0),"COL_CONS":null,"DEVICE-<vodoměr>":12.345}

Zjištění:

- Jednotka m³, krok jedna hodina. Rozlišení je většinou 0,001 m³, vyskytují se i jemnější hodnoty.
- `COL_CONS` v čase T je spotřeba za hodinu **končící** v T: rovná se stav(T) - stav(T - 1 h),
  a to ve všech z více než 2 000 hodin kromě jedné. Statistiky HA se zapisují k **začátku** hodiny.
- Součty hodinových hodnot odpovídají denním hodnotám ve všech 31 porovnaných dnech.
- `Y` + `H` vrátilo všechny hodiny od osazení vodoměru, tedy za méně než rok.
  Jak dlouhou historii portál uchovává, nevíme.
- Řada stavů obsahuje jeden pětihodinový krok tam, kde řada spotřeby žádnou mezeru nemá.
  **Odečty proto brát z ProfileData**; graf spotřeby může chybějící data skrývat.
- Stav jednou klesl o 0,001 m³. To se nesmí vyhodnotit jako výměna vodoměru.
- **Časy nerespektují letní čas.** Denní průběh spotřeby je po 25. říjnu 2026 posunutý
  o hodinu později (97–99 % bootstrapových výběrů); dvě kontrolní porovnání bez změny času
  posun neukazují. Jde o statistický důkaz z jedné domácnosti.
- **Časy považovat za UTC.** Odběr, o kterém víme, že začal v hodině po H:00 SEČ, má čas
  H:00. Řádek tedy pokrývá H:00 až H+1:00 SEČ a tato hodina končí v H:00 UTC. Řádek s časem
  T proto patří ve statistikách k začátku T - 1 h v UTC. (Čas v SEČ označující začátek
  hodiny by dal stejný výsledek.) Jediné pozorování.
- Zjištěné zpoždění při čtení časů jako UTC: asi 5,5 h a asi 2 h.
- V týdenním zobrazení obsahoval graf stále denní řádky.

## Nevíme

- Jak se projeví výpadek dat. Hodiny, kdy se voda prokazatelně neodebírala, ukazují
  podle očekávání stejný stav.
- Jak dlouho relace platí, co portál vrátí po jejím vypršení nebo při špatném hesle,
  zablokování účtu.
- Více míst nebo vodoměrů. Klient je podporuje, vyzkoušeno jen na simulovaném portálu.
- Zda lze stránky s daty otevřít přímo, bez předchozích kroků.
- Podmínky užití pro automatizovaný přístup.

## Doporučení

Číst `storeData` ze stránky ProfileData; prohlížeč na pozadí není potřeba. Přihlášení
a navigace odpovídají projektu vak-pardubice-vodomer (MIT), jehož kód lze s uvedením autora
upravit a použít.
