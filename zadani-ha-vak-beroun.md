# Zadání: integrace VAK Beroun Smart metering do Home Assistantu

Stav: návrh v2 (26. 12. 2026). Položky označené **[VÝCHOZÍ]** jsou předpoklady, které může uživatel změnit. Položky **[ZJISTIT]** vyplynou z fáze 1.

## 1. Cíl

Neoficiální custom integrace pro Home Assistant, která z účtu uživatele na portálu https://zakaznik.vakberoun.cz/ čte údaje chytrého vodoměru a zpřístupní je jako senzory a dlouhodobé statistiky, včetně panelu Energie (voda).

## 2. Co víme a co ne

**Ověřeno**
- Uživatel má na portálu aktivní sekci Smart metering.
- Portál mu ukazuje graf spotřeby po dnech a graf stavu vodoměru v čase.
- Přihlášení: stačil e-mail a heslo, bez CAPTCHA a bez druhého faktoru.
- Stránka Smart Metering má výběr vodoměru (číslo vodoměru a kód odběrného místa s příponou `V1`) a výběr období (například „Last month“).
- Souhrn uvádí čas posledních hodnot a stav vodoměru v m³ na tři desetinná místa, tedy na litry.
- Zpoždění dat: ve 14:23 byla poslední hodnota z 8:00 téhož dne, tedy asi 6 hodin (jediné pozorování).
- Graf stavu má body i v průběhu dne. Vypadá to na hodinový krok, ale není to potvrzené.
- Uživatel má jedno odběrné místo a Home Assistant ve verzi z prosince 2026.
- Podle VAK Beroun posílají vodoměry data několikrát denně.
- Veřejné API ani jeho dokumentace nebyly nalezeny.

**[ZJISTIT] ve fázi 1**
- Technologie a dodavatel portálu; zda sekce Smart metering běží na jiné doméně (iframe, SSO).
- Technické provedení přihlášení: formulář, cookies, token, CSRF; zda se CAPTCHA neobjeví po více pokusech.
- Endpointy pro odběrná místa, stav vodoměru a denní spotřebu; formát odpovědí (JSON, HTML, data vložená ve skriptu).
- Časové pásmo, skutečný krok měření (hodina?), obvyklé zpoždění a délka dostupné historie.
- Zda se rozlišení mění podle zvoleného období.
- Jak portál zobrazuje výpadek dat: mezerou, nebo opakováním poslední hodnoty. Rovné úseky v grafu ověřit u uživatele.
- Platnost relace a chování po jejím vypršení.
- Zda portál nabízí export (CSV, XLSX), který by byl stabilnější než interní API.

## 3. Pravidla

- Pouze čtení, pouze účet a odběrná místa uživatele. Žádné požadavky, které na portálu něco mění (zálohy, kontakty, samoodečet, limity).
- Neobcházet CAPTCHA, 2FA ani jinou ochranu. Pokud brání automatickému přihlášení, zastavit se a předložit možnosti.
- Nezkoušet cizí identifikátory, neskenovat a nehádat endpointy. Vycházet jen z provozu, který vyvolá běžné používání portálu.
- Před fází 2 projít podmínky užití portálu a upozornit na ustanovení o automatizovaném přístupu.
- Heslo nikdy nežádat v chatu. Pro lokální testy ho uživatel sám uloží do `.env`.
- `.env`, `*.har` a složka `captures/` musí být v `.gitignore` ještě před prvním commitem.
- Do repozitáře, logů a testovacích dat nesmí heslo, cookies, tokeny, jméno, adresa, číslo smlouvy, odběrného místa ani vodoměru.

## 4. Fáze 1: průzkum API (bez programování integrace)

**Podklad od uživatele:** soubor HAR z prohlížeče, uložený lokálně do `captures/`.
1. Otevřít anonymní okno, vývojářské nástroje, záložka Síť, zapnout „Zachovat protokol“.
2. Přihlásit se, otevřít Smart metering, zobrazit oba grafy a změnit období (den, měsíc, starší data).
3. Exportovat HAR a odhlásit se.

HAR obsahuje heslo a cookies. Nesmí se nikam nahrávat. První krok je lokální skript, který vytvoří očištěnou kopii; dál se pracuje jen s ní.

**Výstupy**
- `docs/api.md`: přihlášení, endpointy, parametry, ukázky anonymizovaných odpovědí, chybové stavy, omezení.
- Malý skript, který se přihlásí údaji z `.env` a vypíše poslední stav vodoměru a denní spotřebu za 7 dní.
- Doporučení: JSON API, export, nebo parsování HTML, s odůvodněním.

**STOP:** Předložit výsledky uživateli a počkat na schválení. Integraci zatím nepsat.

## 5. Fáze 2: integrace

### Funkce
- Nastavení přes UI (config flow): e-mail a heslo.
- Podpora libovolného počtu odběrných míst a vodoměrů na jednom účtu. Integrace je sama najde a uživatel vybere, které chce sledovat. Víc vodoměrů testovat na umělých datech, protože uživatel má jen jeden.
- Podpora více účtů (více záznamů integrace).
- Dodatečné nastavení (options flow): interval stahování, délka načtené historie, limity pro únik.
- Opětovné přihlášení přes UI (reauth) po změně hesla.
- Zařízení v HA pro každý vodoměr.

### Entity
| Entita | Jednotka | Poznámka |
|---|---|---|
| Stav vodoměru | m³ | `device_class: water`, `state_class: total_increasing` |
| Spotřeba za poslední uzavřený den | L | datum měření v atributu |
| Spotřeba v aktuálním měsíci | m³ | **[VÝCHOZÍ]** dopočítat, pokud ji portál neposkytuje |
| Čas posledního odečtu | časové razítko | diagnostická, pozná se z ní výpadek dat |
| Podezření na únik | binární senzor, `device_class: problem` | viz Hlídání úniku |
| Nadměrná denní spotřeba | binární senzor, `device_class: problem` | viz Hlídání úniku |

### Hlídání úniku
- **Trvalý odběr:** zapne se, když za posledních 24 hodin měření není ani jedna hodina s nulovou spotřebou. Délka okna i tolerance v litrech jsou nastavitelné. **[VÝCHOZÍ]** 24 h, tolerance 0 L.
- **Nadměrná spotřeba:** zapne se, když spotřeba za den překročí limit v litrech. **[VÝCHOZÍ]** vypnuto, dokud uživatel limit nezadá.
- Pokud se potvrdí hrubší krok než hodina, pravidlo pro trvalý odběr znovu navrhnout a probrat s uživatelem.
- Vyhodnocovat podle času měření. Když jsou data neúplná nebo starší než 24 hodin **[VÝCHOZÍ]**, stav je „neznámý“, nikdy „v pořádku“.
- README musí uvést, že data mají několikahodinové zpoždění, takže nejde o ochranu proti havárii (prasklé potrubí). Na tu je potřeba lokální čidlo zaplavení nebo uzávěr.
- Přidat ukázkovou automatizaci s notifikací do telefonu.
- Limity na samotném portálu integrace nemění.

### Historie a panel Energie
- Data přicházejí se zpožděním, proto je zapisovat k času měření, ne k času stažení.
- Použít dlouhodobé statistiky HA (`async_add_external_statistics`). Aktuální podobu API a povinná metadata ověřit v dokumentaci cílové verze HA.
- Potvrdí-li se hodinový krok, ukládat hodinové statistiky vypočtené ze stavu vodoměru.
- Při první instalaci načíst dostupnou historii. Délka je nastavitelná, **[VÝCHOZÍ]** 12 měsíců.
- Opakovaný import nesmí vytvořit duplicity ani skok v součtu. Zpětně opravená data se mají přepsat.
- Jsou-li k dispozici jen denní součty, nerozpočítávat je uměle do hodin.
- V README uvést, kterou jedinou položku přidat do panelu Energie, aby se spotřeba nepočítala dvakrát.

### Stahování
- **[VÝCHOZÍ]** každých 6 hodin s náhodným posunem; interval nastavitelný, minimum 1 hodina.
- Relaci používat opakovaně, nepřihlašovat se při každém dotazu.
- Při chybě prodlužovat interval. Při odmítnutém hesle se nepřihlašovat dokola, ale spustit reauth.

### Okrajové případy
- Výměna vodoměru (stav klesne, změní se číslo).
- Chybějící dny a pozdě doručená data.
- Přechod na letní a zimní čas (Europe/Prague).
- Desetinná čárka, záměna L a m³.
- Odstávka nebo změna portálu: srozumitelná chyba, zachovat poslední známé hodnoty.

## 6. Technické požadavky

- Python, asynchronně, `aiohttp` přes sdílenou session HA, `DataUpdateCoordinator`.
- Klient API oddělit od kódu pro HA, aby šel testovat samostatně.
- Nepoužívat headless prohlížeč. Pokud by byl nezbytný, nejdřív to probrat s uživatelem.
- Doména integrace: `vak_beroun` **[VÝCHOZÍ]**.
- Struktura kompatibilní s HACS. Repozitář je zatím soukromý, časem může být zveřejněn, proto musí být od prvního commitu bez osobních údajů, a to i v historii gitu. HACS se soukromými repozitáři nemusí fungovat, proto v README popsat i ruční instalaci.
- Licenci zvolit až před zveřejněním, po dohodě s uživatelem.
- Překlady: čeština a angličtina.
- Diagnostika ke stažení s odstraněnými citlivými údaji.
- Minimální verze HA: 2026.12 **[VÝCHOZÍ]**. Přesnou verzi uživatele ověřit před fází 2.

## 7. Inspirace

Nejdřív ověřit, zda portál nepoužívá stejný systém jako některý z těchto projektů. Kód přebírat jen v souladu s licencí.
- OVAK Ostrava: https://github.com/fialekmartin/ovak-water
- BVK Brno: https://github.com/filipi992062/BVK-vodomer
- BVK Brno, jiná verze: https://github.com/rds76/bvk_water_monitor
- BVS Bratislava: https://github.com/proocho/ha-bvs

## 8. Mimo rozsah

- Lokální čtení vodoměru rádiem (Wireless M-Bus) nebo kamerou.
- Vyúčtování, platby a změny na účtu.
- Vlastní karta pro dashboard.
- Změna limitů a upozornění na straně portálu.

## 9. Hotovo, když

- [ ] Integrace se nastaví z UI bez úprav YAML.
- [ ] Stav vodoměru a denní spotřeba za 7 po sobě jdoucích dní odpovídají portálu.
- [ ] Historie je v panelu Energie u správných dnů a bez dvojího započtení.
- [ ] Restart HA ani opakovaný import nezmění součty.
- [ ] Více odběrných míst a vodoměrů funguje na testovacích datech, každý má vlastní zařízení a statistiky.
- [ ] Senzory úniku správně reagují na trvalý odběr, běžný den, nulovou spotřebu i chybějící data.
- [ ] Vypršení relace se vyřeší samo; špatné heslo vyvolá reauth.
- [ ] Automatické testy klienta, importu statistik a okrajových případů procházejí na anonymizovaných datech.
- [ ] V repozitáři ani v logách nejsou citlivé údaje.
- [ ] README popisuje instalaci, omezení a to, že jde o neoficiální projekt.

## 10. Postup pro Claude Code

1. Přečti celé zadání a vypiš nejasnosti.
2. Založ repozitář a `.gitignore`.
3. Proveď fázi 1 a zastav se.
4. Po schválení navrhni plán fáze 2, pak ji implementuj po malých krocích s testy.
5. Co nelze ověřit, výslovně označ. Nevymýšlej endpointy ani formáty odpovědí.
