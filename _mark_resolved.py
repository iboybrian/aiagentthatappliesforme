import sys
sys.path.insert(0, '.')
from jobbot import review

NOTES = {
    1081: "Skip válido: posting restringido a Brasil (location_raw restrictions=[Brazil]); no es login ni bug. No aplica desde Guatemala.",
    1154: "Skip válido: captura del modal 'Location not eligible', vacante 'Available in Mexico' (resuelve Miebach). Sin Guatemala.",
    1214: "Skip válido: modal 'Location not eligible', 'Available in Brazil' (Profit-Tech). Sin Guatemala.",
    1231: "Skip válido: posting restringido a México (location_raw restrictions=[Mexico]).",
    1235: "Skip válido: modal 'Location not eligible', Argentina/Brasil/México/Polonia/Ucrania (Helpware). Sin Guatemala.",
    1238: "Skip válido: modal 'Location not eligible', 'Available in Mexico' (NTT DATA lead). Sin Guatemala.",
    1239: "Skip válido: modal 'Location not eligible', 'Available in Mexico' (NTT DATA). Sin Guatemala.",
    1283: "Skip válido: posting restringido a México (location_raw restrictions=[Mexico]).",
    1345: "Skip válido por datos: la lista de 148 países del posting no incluye Guatemala (location_raw); bloqueo del modal, no login. Ojo: la lista de Himalayas omite Guatemala, posible falla de la fuente.",
    1395: "Skip válido: posting restringido a Puerto Rico/EEUU (location_raw restrictions=[Puerto Rico, United States]).",
    1412: "Skip válido: modal 'Location not eligible', Argentina/Colombia/México (Super Speciosa). Sin Guatemala.",
    1437: "Skip válido: modal 'Location not eligible', Bolivia/Chile/Colombia (Talent Sam). Sin Guatemala.",
    1448: "Skip válido: posting restringido a Argentina/Uruguay (location_raw restrictions=[Argentina, Uruguay]).",
    1501: "Skip válido: modal 'Location not eligible', 'Available in Brazil' (Holos Media). Sin Guatemala.",
    1548: "Skip válido: posting restringido a Colombia (location_raw restrictions=[Colombia]).",
    1554: "Skip válido: modal 'Location not eligible', 'Available in Brazil' (Vetta Tecnologia). Sin Guatemala.",
    1565: "Skip válido por datos: la lista de 148 países del posting no incluye Guatemala (location_raw). Ojo: posible falla de la lista de Himalayas.",
    1575: "Skip válido: modal 'Location not eligible', 'Available in Brazil' (Capgemini). Sin Guatemala.",
    1584: "Skip válido: posting restringido a Colombia (location_raw restrictions=[Colombia]).",
    2849: "Skip válido: captura del modal 'This job is no longer open' — la vacante de Talan dejó de aceptar aplicaciones. (location_raw decía Asunción, Paraguay.)",
    2848: "Skip válido: captura del modal 'This job is no longer open' — la vacante de Talan dejó de aceptar aplicaciones. (location_raw decía São Paulo, Brazil.)",
    2894: "Fallo transitorio 402 DeepSeek superado: la aplicación #35 se envió y quedó 'submitted' el 2026-12-08 06:41.",
    1778: "Fallo 'no form found' superado: la aplicación #33 se envió y quedó 'submitted' el 2026-12-08 06:48.",
    2034: "Fallo 'no form found' superado: la aplicación #34 se envió y quedó 'submitted' el 2026-12-08 06:48.",
}

for jid, note in NOTES.items():
    n = review.mark_resolved(jid, note)
    print(f"job {jid}: {n} entradas marcadas")