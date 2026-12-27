"""The pictures: one for each show, on the player's 16x16 display and on the page, and the app's own icon.

`#` is white, `o` a dark shade of the show's color, `.` the color itself. Up to 14x14, centered. The words after
the name are what a new show's own name is searched for, top to bottom, so the more telling ones come first.
A show can have a letter instead, or a picture of its own: `own:` and 16x16 RGBA pixels in base64, made by the page or `own()`.
"""
import base64, re, struct, zlib

ART = """\
question why question ask curious wonder
.############.
#####oooo#####
####oo##oo####
########oo####
#######oo#####
######oo######
##############
######oo######
.############.
...###........
...##.........
...#..........

brain brain mind
...###o###...
.#####o#####.
.#oo##o##oo#.
####o#o#o####
######o######
#ooo##o##ooo#
###o##o##o###
######o######
.##oo#o#oo##.
.#####o#####.
...###o###...

flask science scientist lab experiment chemistry
..########..
....#..#....
....#..#....
....#..#....
...##..##...
...#....#...
..##....##..
..########..
.####oo####.
.####oo#o##.
############
.##########.

rocket space rocket astronaut nasa
.....##.....
....####....
...######...
...######...
...##oo##...
...##oo##...
...######...
..########..
.##.####.##.
##..####..##
#....oo....#
....o..o....

ship pirate ship boat sail adventure
......###.....
......o##.....
...###o####...
..####o#####..
..####o#####..
..####o#####..
...###o####...
......o.......
##....o.....##
##############
.###o#oo#o###.
..##########..

dino dino dinosaur fossil
.........####.
.........#o###
.........#####
.........###..
........###...
.......###....
...#######....
..#########...
.##########...
##########....
#.##.##.##....
..##....##....
..##....##....

moon moon night sleep sleepy bedtime dream lullaby
...#####....
.####.......
.###.....#..
###.....###.
###......#..
###.........
####........
####.......#
.#####...###
.##########.
..########..
....####....

fire campfire camp fire
.....#......
.....##.....
....###..#..
.#..####.##.
.##.#######.
.####o#####.
.###oo#####.
.###ooo###..
..##ooo##...
...#####....
oo........oo
..oooooooo..
oo........oo

note music song sing melody
....########
....########
....##....##
....##....##
....##....##
....##....##
....##....##
..####..####
.#####.#####
.#####.#####
..###...###.

robot robot computer tech invention
.....##.....
.....oo.....
..########..
..#oo##oo#..
..#oo##oo#..
..########..
..##oooo##..
..########..
.....oo.....
############
#.########.#
#.##oooo##.#
..########..
..##....##..

magnifier mystery mysteries detective clue spy secret
..#####.....
.#ooooo#....
#oo##ooo#...
#o#ooooo#...
#ooooooo#...
#ooooooo#...
#ooooooo#...
.#ooooo#....
..#######...
.......###..
........###.
.........##.

ghost ghost monster spooky haunted
....####....
..########..
.##########.
.##oo##oo##.
###oo##oo###
############
#####oo#####
#####oo#####
############
############
##.##..##.##
#...#..#...#

castle castle fairy knight history
......o##....
......o##....
#.#...o...#.#
###.#.#.#.###
#############
#o#########o#
#o#########o#
#####ooo#####
####ooooo####
####ooooo####
####ooooo####

crown king queen prince princess royal
.....##.....
#....##....#
##..####..##
###.####.###
############
##o##oo##o##
############
.oooooooooo.
.##########.

octopus ocean sea octopus underwater
...######...
..########..
.##########.
.##o####o##.
.##o####o##.
.##########.
.####oo####.
..########..
.##.#..#.##.
##.##..##.##
#..#....#..#
...##..##...

fish fish shark
.....###......
....#####...##
..#########.##
.##o#########.
############..
############..
.############.
..#########.##
....#####...##
.....###......

bee bee bug insect
....##.##....
...#######...
....#####....
..##o##o##...
.###o##o####.
####o##o##o##
####o##o#####
.###o##o####.
..##o##o##...

butterfly butterfly
....o...o....
.###.o.o.###.
#####.o.#####
##oo##o##oo##
##oo##o##oo##
.#####o#####.
..####o####..
.#####o#####.
.##o##o##o##.
.#####o#####.
..###...###..

snail snail slow
...#####......
..#ooooo#..#.#
.#o#####o#.#.#
.#o#ooo#o#.###
.#o#o##o##.#o#
.#o#oooo#..###
.##o####o####.
..#ooooo####..
##############
.############.

owl owl bird wise
##........##
###.####.###
############
#oooo##oooo#
#o##o##o##o#
#o##o##o##o#
#oooo##oooo#
#####oo#####
##o##oo##o##
###o#oo#o###
.##########.
..##....##..

cat cat kitten
#..........#
##........##
###......###
############
############
##oo####oo##
##oo####oo##
############
#####oo#####
###o#oo#o###
.###o##o###.
..########..

paw animal wild wildlife zoo pet dog puppy
...##..##...
..###..###..
..###..###..
#..##..##..#
##........##
###..##..###
.##.####.##.
...######...
..########..
..########..
..###..###..

leaf nature garden plant terrestrial
.........###
......######
....########
...######o##
..######o##.
..#####o###.
.#####o####.
.####o####..
.###o####...
.##o####....
..o###......
.o..........

tree tree forest wood outdoor
.....##.....
....####....
...######...
..########..
....####....
...######...
..########..
.##########.
...######...
..########..
############
.....oo.....
.....oo.....

globe world earth geography travel country
....####....
..##oo####..
.#oooo##o##.
.#ooooo#oo#.
###ooo##ooo#
####o###ooo#
###oo####o##
###ooo######
.##oo####o#.
.##o####oo#.
..########..
....####....

planet planet universe galaxy astronomy
....######....
...########...
..###oo#####..
..##o#######..
.o##########o.
o.##########.o
ooo########ooo
..oooooooooo..
...########...
....######....

train train truck car engine
######....###
.#oo#......#.
.#oo#..##..#.
.############
.############
.############
#############
.ooo.ooo.ooo.
.o#o.o#o.o#o.
.ooo.ooo.ooo.

bulb idea inventor think thinking smart
....####....
..########..
.##########.
.##########.
.###o##o###.
.####oo####.
..###oo###..
...##oo##...
...######...
...oooooo...
...######...
....oooo....

numbers number math maths count counting
.############.
##############
##o##oo##ooo##
#oo#o##o####o#
##o####o####o#
##o###o###oo##
##o##o######o#
##o#o#######o#
##o#oooo#ooo##
##############
.############.

bike bike bicycle cycling
..###....##...
...#......#...
...########...
.###.#..#.###.
#...#.##.#...#
#.######.#.#.#
#...#....#...#
.###......###.

tooth body health doctor medicine
.####..####.
############
############
############
###o####o###
###o####o###
############
.###oooo###.
.##########.
.####..####.
..###..###..
..##....##..

apple food cook cooking kitchen eat lunch
......o.....
.....o.###..
.....o###...
.###.oo.###.
#####oo#####
############
##o#########
##o#########
##oo########
############
.##########.
.##########.
..###..###..

brush art artist paint painting draw drawing craft
..........##
.........###
........###.
.......###..
......###...
....oo##....
...oooo.....
..##ooo.....
.####o......
.####.......
####........
##..........

drum drum band rhythm beat
##........##
.##......##.
..##....##..
..########..
##oooooooo##
############
#o##o##o##o#
#o##o##o##o#
#o##o##o##o#
############
oooooooooooo
.##########.

key puzzle riddle escape unlock
..####........
.######.......
###oo###......
##oooo########
##oooo########
###oo###.##.##
.######..##.##
..####........

gift holiday christmas birthday party gift
.###....###.
.#.##..##.#.
..###oo###..
############
#####oo#####
#####oo#####
oooooooooooo
.####oo####.
.####oo####.
.####oo####.
.####oo####.
.####oo####.

cloud weather rain storm cloud climate
....####.....
...######....
.#########...
###########..
#############
#############
.###########.
.............
..#...#...#..
.#...#...#...

dice game trivia quiz play
.##########.
############
##oo####oo##
##oo####oo##
############
#####oo#####
#####oo#####
############
##oo####oo##
##oo####oo##
############
.##########.

ball sport soccer football baseball basketball ball
....####....
..#oo##oo#..
.##########.
.####oo####.
o###oooo###o
o###oooo###o
#####oo#####
############
.#oo####oo#.
.#oo####oo#.
..########..
....####....

smiley joke funny silly laugh laughing comedy happy
....####....
..########..
.##########.
.##o####o##.
###o####o###
############
############
##o######o##
.##o####o##.
.###oooo###.
..########..
....####....

book story stories tale book reading library
.####...####.
######.######
#oooo#o#oooo#
######o######
#oooo#o#oooo#
######o######
#ooo##o##ooo#
######o######
######o######
.oooo#o#oooo.
.....ooo.....

sun sun sunny morning day
......##......
.#....##....#.
..#........#..
....######....
...########...
...##o##o##...
##.########.##
##.########.##
...#o####o#...
...##oooo##...
....######....
..#........#..
.#....##....#.
......##......

heart love heart kind kindness feeling
.###....###.
#####..#####
############
############
############
.##########.
..########..
...######...
....####....
.....##.....

mic news radio talk interview
....####....
...######...
...#o##o#...
...######...
...#o##o#...
...######...
.#.######.#.
.#..####..#.
.##......##.
..########..
.....##.....
.....##.....
...######...

star star
.....##.....
.....##.....
....####....
....####....
############
.##########.
..##o##o##..
...#o##o#...
..########..
..###..###..
.###....###.
.#........#.
"""
PICTURES, WORDS = {}, {}
for block in ART.strip().split("\n\n"):
    head, *rows = block.split("\n")
    name, *words = head.split()
    PICTURES[name], WORDS[name] = rows, set(words)

# The best of Yoto's own for the same subjects, by its ID there. It has none for the others, or a poor one.
YOTO = dict(line.split() for line in """\
flask 8Lp7lzhrxYOoOgwXV6HV3y7A6ufPvx789IZPff7EEqA
rocket _txyVO7efmOQw-mMbWuO0IQnKnLZV_XN7OS1s_4MdC4
ship gxr8HxFEK0bvpI15oV_ySCyv8TvUJRDnDQVPIf5Qojc
dino Dsd3p90qIgGz_wQtf92vKep1ZlDU-_t_9_ZzwYD0lkE
moon GAvCuUCyEJhyYiZ6fJFfIBHkyblyHBvTlhsz4UantDM
fire uE3qAf16H1tYVYgbu2kgOTldcLLfFarPLlZsZ9I9wOo
note _WWpLHoOj6iqeREcGkJnGlsis2QSF6znM0UPFdXTjf8
robot zSSkg9JHZwR7FyUnNBFieSk1zhybbzTPJAR3Am8RHVU
magnifier 96vj6NNbs25YDHJ38Wr93fpQd8QO1oWUWpeBBiOYh4k
castle BqUWAfKjymu3yzksZkUki8jo4D7Nz-kb37pyDxh1Sh8
crown 0Itru93LwOy2xTEDs0eEm__pWZWAUgdbOhifIWQsKSw
octopus ynMsNqGg8Hp7iyQGz7UkzvfCg8g9melNfCgbyILW2M0
fish 02qfqNBrky2vF65NYnQphJvzR8GkFrLqCqkYL_8Ejag
bee kolx6zUneBrQ6-FFY9u2ceXAFvYzb2Vzk5arWCeAfg0
butterfly lqbDQVltvARrPEuEZHqzX_HyHwp6zwgn6kI9HJ-6JW0
snail 6OwRa9nWRdQ44ZIC16FQ2WIovScTAvuyL1xuhxJ8d0I
owl 6n585_H2EwO4xZOxNGqjASB6yFxaEyQGbDWvTd5n1ZM
cat WEc-l35N7Jo5WAJhHvb1E0kSNAD2Vvz5FvvZAnuURFo
paw ofY8wO3KyMxEZ_7d0WVkqFQb6gWFmaiZ8oPwnTUHHS4
leaf BWxITAgCaaJ7Iidau0P8cr0znqZTANriShU_ZfDwCmQ
globe LFGuO-YB89xPlqIoQqs06t2JlhhBPAqq05oEhlGPuY8
planet PJlVCnEJRm2GyDl5p5RVP4DibIFoajBHmiYuLrgaT84
train 97XI9ISlxROKnPtE21khTHl1YrXY4x5hqDCQ34F81Vo
bike FjV3m42wYtF1MpeE2-5Ee_RnKT7cVq1yjhA8AacOAO4
tooth I1qmyTd1p6jDMw1u3XtuIrAGv7G0vOaQxYCCzUFeSkk
apple PbV9JwD5FEcYPR-Vc3iQzhS6IzAqSuONNeBwJOLwKOM
brush Fcg9fEJJVJmmXPfyKxsRIL0MQ5uRzsbI9oJ2yuzNZ0s
drum lA8ooFcsr-ngx-lmrQxqmFe4fXhOXTJ0tP4vyk7vuQY
key Rrj9ZSZonatOL5Li8qrWo97qPIVTziQz5FqnQ8nEz6M
gift aYZuAy1tBXz1jvgLLKu9lmDKizv3Pu8WSdwxsGa1JXw
cloud Vu4lpBBXYpOxVynT9YHakTTnLbKMywGPpO8-4Me1cGE
dice g19hi-1oiNldAcU1nI-atvOm6RxLTfNDRTSdcIA57XE
ball 0Okwjjy22fAbLtmGls6144g_YunzEAvXCUg4ozzn32Q
smiley CfeVWoQtDUMnxmlOJ8_0TfqlkFsjDtGZZrsVb5A08RI
book oCMXp05T6goR11wDmp2jr4KCEi8_i1KBfISZgKWyU48
sun W-2RUBud_e1PlHw03Mj73sqyLKibjZjNfyiQ1GWtvx4
heart S-XNYlHoR712LU0EITXlSTe9MPrWPcaYpnEY7TiJF0w
mic JWynyloR5QeGMdlyEJzIMypkmaLY_1D8zffkfxB639Y
star aG-BgnJ1Rc38ax9ikcc-XW3d2j-U2DHQGm3FpnCbzzs""".split("\n"))

LETTERS = """\
? 01110 10001 00001 00110 00100 00000 00100
! 00100 00100 00100 00100 00100 00000 00100
0 01110 10001 10011 10101 11001 10001 01110
1 00100 01100 00100 00100 00100 00100 01110
2 01110 10001 00001 00010 00100 01000 11111
3 11110 00001 00001 01110 00001 00001 11110
4 00010 00110 01010 10010 11111 00010 00010
5 11111 10000 11110 00001 00001 10001 01110
6 01110 10000 10000 11110 10001 10001 01110
7 11111 00001 00010 00100 01000 01000 01000
8 01110 10001 10001 01110 10001 10001 01110
9 01110 10001 10001 01111 00001 00001 01110
A 01110 10001 10001 11111 10001 10001 10001
B 11110 10001 10001 11110 10001 10001 11110
C 01110 10001 10000 10000 10000 10001 01110
D 11110 10001 10001 10001 10001 10001 11110
E 11111 10000 10000 11110 10000 10000 11111
F 11111 10000 10000 11110 10000 10000 10000
G 01110 10001 10000 10111 10001 10001 01110
H 10001 10001 10001 11111 10001 10001 10001
I 01110 00100 00100 00100 00100 00100 01110
J 00111 00010 00010 00010 00010 10010 01100
K 10001 10010 10100 11000 10100 10010 10001
L 10000 10000 10000 10000 10000 10000 11111
M 10001 11011 10101 10101 10001 10001 10001
N 10001 11001 10101 10011 10001 10001 10001
O 01110 10001 10001 10001 10001 10001 01110
P 11110 10001 10001 11110 10000 10000 10000
Q 01110 10001 10001 10001 10101 10010 01101
R 11110 10001 10001 11110 10100 10010 10001
S 01111 10000 10000 01110 00001 00001 11110
T 11111 00100 00100 00100 00100 00100 00100
U 10001 10001 10001 10001 10001 10001 01110
V 10001 10001 10001 10001 10001 01010 00100
W 10001 10001 10001 10101 10101 11011 10001
X 10001 10001 01010 00100 01010 10001 10001
Y 10001 10001 01010 00100 00100 00100 00100
Z 11111 00001 00010 00100 01000 10000 11111"""
LETTERS = {k: v.replace("0", ".").replace("1", "#").split() for k, v in (line.split(" ", 1) for line in LETTERS.split("\n"))}

# The app's own icon: a cassette. B is its case, W the label, D the dark parts, the rest the stripes.
CASSETTE = """\
.BBBBBBBBBBBBBB.
BBBBBBBBBBBBBBBB
BWWWWWWWWWWWWWWB
BRRRRRRRRRRRRRRB
BYYYYYYYYYYYYYYB
BWWDDDWWWWDDDWWB
BWWDWDDDDDDWDWWB
BWWDDDWWWWDDDWWB
BWWWWWWWWWWWWWWB
BBBBBBBBBBBBBBBB
BBBBDDDDDDDDBBBB
.BBDDDDDDDDDDBB.""".split()
INKS = {"B": "#5468f5", "W": "#ffffff", "D": "#1f2547", "R": "#ff7a59", "Y": "#ffcf4a"}


def rgba(color):
    return bytes(int(color[i:i + 2], 16) for i in (1, 3, 5)) + b"\xff"


def png(px, zoom=1):
    """Rows of RGBA pixels as a PNG, each pixel `zoom` wide and high."""
    size = len(px) * zoom
    rows = b"".join((b"\0" + b"".join(p * zoom for p in r)) * zoom for r in px)
    part = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))


def own(data):
    """A 16x16 PNG with see-through parts, the kind Yoto has, as a show keeps it. ValueError for any other."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[16:29] != struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0):
        raise ValueError("not a 16x16 PNG")
    at, packed = 8, b""
    while at + 8 <= len(data):
        size = int.from_bytes(data[at:at + 4], "big")
        if data[at + 4:at + 8] == b"IDAT":
            packed += data[at + 8:at + 8 + size]
        at += 12 + size
    try:
        raw = zlib.decompressobj().decompress(packed, 16 * 65)
    except zlib.error:
        raise ValueError("a damaged PNG") from None
    if len(raw) != 16 * 65 or max(raw[::65]) > 4:
        raise ValueError("a damaged PNG")
    px, up = b"", bytes(64)
    for y in range(0, 16 * 65, 65):  # each row says how it was guessed from the pixels to its left and above
        row = bytearray(raw[y + 1:y + 65])
        for i in range(64):
            a, b, c = row[i - 4] if i > 3 else 0, up[i], up[i - 4] if i > 3 else 0
            row[i] = (row[i] + (0, a, b, (a + b) // 2, min((a, b, c), key=lambda v: abs(a + b - c - v)))[raw[y]]) & 255
        px, up = px + row, row
    return "own:" + base64.urlsafe_b64encode(px).decode().rstrip("=")


def stamp(px, rows, inks):
    top, left = (len(px) - len(rows)) // 2, (len(px) - len(rows[0])) // 2
    for y, row in enumerate(rows):
        for x, bit in enumerate(row):
            if bit in inks:
                px[top + y][left + x] = inks[bit]
    return px


def known(name):
    return name in PICTURES or name in LETTERS or bool(re.fullmatch(r"own:([A-Za-z0-9_-]{1024}|[A-Za-z0-9_-]{1366})", name))


def dark(show):
    """Is this show's picture on black? If nobody chose: Yoto's are drawn for that, our white shapes need their color."""
    return show.get("dark", show["icon"].startswith("own:"))


def picture(name, color, dark=False):
    """A show's 16x16 picture, on its color or on black, which is unlit on the player."""
    ground = rgba("#000000" if dark else color)
    if name.startswith("own:") and known(name):
        raw = base64.urlsafe_b64decode(name[4:] + "=" * (-len(name) % 4))
        if len(raw) == 768:  # from before see-through parts were kept
            dots = [raw[i:i + 3] + b"\xff" for i in range(0, 768, 3)]
        else:
            dots = [bytes((v * raw[i + 3] + w * (255 - raw[i + 3])) // 255 for v, w in zip(raw[i:i + 3], ground)) + b"\xff"
                    for i in range(0, 1024, 4)]
        return png([dots[y:y + 16] for y in range(0, 256, 16)])
    shade = rgba(color) if dark else bytes(int(v * .35) for v in ground[:3]) + b"\xff"  # a dark shade is lost on black
    rows = PICTURES.get(name) or LETTERS.get(name.upper()) or LETTERS["?"]
    return png(stamp([[ground] * 16 for _ in range(16)], rows, {"#": b"\xff" * 4, "o": shade}))


def logo(ground=None):
    """The app's icon, about 256 wide: see-through, or on a color with room around it for a phone's home screen."""
    size, inks = 22 if ground else 16, {k: rgba(v) for k, v in INKS.items()}
    return png(stamp([[rgba(ground) if ground else bytes(4)] * size for _ in range(size)], CASSETTE, inks), 256 // size)


def spoken(name):
    """The words of a name, without the s of a plural."""
    said = "".join(c if c.isalnum() else " " for c in name.lower()).split()
    return [*said, *(w[:-1] for w in said if len(w) > 3 and w.endswith("s"))]


def fits(name):
    return [x for x in PICTURES if WORDS[x] & set(spoken(name))]


def suggest(name, taken, yoto={}, near=()):
    """A picture for a new show that is not on the card yet: one that fits its name, otherwise a neutral one from the
    end of the list. `yoto` has Yoto's own by ID, used where there is a good one, and `near` more that fit the name."""
    pick = lambda names: [yoto.get(YOTO.get(x), x) for x in names if x not in taken]
    free = [x for x in [*pick(fits(name)), *near, *pick(reversed(PICTURES))] if x not in taken]
    return free[0] if free else list(PICTURES)[-1]
