# Użytkownicy i role

Rdzeń nie ma kont ani logowania: serwer związany z tym komputerem pozwala na wszystko, serwer
otwarty na sieć jest tylko do czytania (ustawienia, pobieranie i import zamknięte). Logowanie
dokłada moduł (`Module.request_gates`; to, co rdzeń wie o zalogowanej osobie, jest w `web/person.py`),
a role to `czytelnik` (tylko czyta), `recenzent` (zatwierdza, poprawia odczyt)
i `administrator` (także ustawienia i moduły). Autor decyzji w dzienniku to login z
`actor.CURRENT`, a bez zalogowanej osoby `system`.
