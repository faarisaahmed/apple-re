# Photos

`Photos.sqlite` has the same tables on a Mac and an iPhone.

| | Mac library | iPhone backup |
|---|---|---|
| Original | `originals/<ZDIRECTORY>/<ZFILENAME>` | `Media/<ZDIRECTORY>/<ZFILENAME>` |
| Live Photo video | `originals/<X>/<uuid>_3.mov` | same name, `.MOV` |
| RAW half of a RAW+JPEG pair | `originals/<X>/<uuid>_4.<type>` | same name, RAW type |
| Edited version | `resources/renders/<X>/<uuid>_1_201_a.jpeg` | `Media/PhotoData/Mutations/.../FullSizeRender.jpg` |

- Join tables such as `Z_35ASSETS` are numbered differently in each version, so we find them by their columns.
- Latitude and longitude of -180 mean "no location".
- Originals on the Mac were checked on a real library; the other rows come from published descriptions.

## Public shared albums

`POST https://pNN-sharedstreams.icloud.com/<token>/sharedstreams/webstream` with `{"streamCtag":null}` lists an album; `webasseturls` with `{"photoGuids":[...]}` returns short-lived addresses, keyed by checksum. `NN` comes from the token's first characters in base 62. Any server works: the wrong one answers with status 330 and `{"X-Apple-MMe-Host": ...}` (seen live).
