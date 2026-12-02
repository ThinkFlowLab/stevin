"""Two single-stroke Hershey fonts, Roman simplex (`futural`) and Greek simplex (`greeks`), as the stevindraw labels need them.

Data from the Hershey fonts (A. V. Hershey, U.S. National Bureau of Standards, 1967), whose use is unrestricted as long as
that origin is acknowledged, taken from the MIT-licensed Hershey-Fonts 2.1.0 package (Copyright (c) 2020 apshu).
Encoding: each glyph is (left, right, strokes); strokes are joined by " R", and each point is two characters,
x and y offset by ord("R"), y pointing down, the base line at y = 9 and the cap line at y = -12.

Below the data, the layout: standard library only, so that the workspace server,
which has no numpy, draws typed text with the same glyphs as a figure's labels (server/typed.py). `layout` is what a
label is drawn with; `typeset` is what the text tool's `text` event becomes, every stroke tagged with its glyph, its line
and the span of the source it came from."""

import math
import re
import unicodedata

ROMAN = {
    ' ': (-8, 8, ''),
    '!': (-5, 5, 'RFRT RRYQZR[SZRY'),
    '"': (-8, 8, 'NFNM RVFVM'),
    '#': (-10, 11, 'SBLb RYBRb RLOZO RKUYU'),
    '$': (-10, 10, 'PBP_ RTBT_ RYIWGTFPFMGKIKKLMMNOOUQWRXSYUYXWZT[P[MZKX'),
    '%': (-12, 12, '[FI[ RNFPHPJOLMMKMIKIIJGLFNFPGSHVHYG[F RWTUUTWTYV[X[ZZ[X[VYTWT'),
    '&': (-13, 13, '\\O\\N[MZMYNXPVUTXRZP[L[JZIYHWHUISJRQNRMSKSIRGPFNGMIMKNNPQUXWZY[[[\\Z\\Y'),
    "'": (-5, 5, 'RHQGRFSGSIRKQL'),
    '(': (-7, 7, 'VBTDRGPKOPOTPYR]T`Vb'),
    ')': (-7, 7, 'NBPDRGTKUPUTTYR]P`Nb'),
    '*': (-8, 8, 'RLRX RMOWU RWOMU'),
    '+': (-13, 13, 'RIR[ RIR[R'),
    ',': (-4, 4, 'SWRXQWRVSWSYQ['),
    '-': (-13, 13, 'IR[R'),
    '.': (-4, 4, 'RVQWRXSWRV'),
    '/': (-11, 11, '[BIb'),
    '0': (-10, 10, 'QFNGLJKOKRLWNZQ[S[VZXWYRYOXJVGSFQF'),
    '1': (-10, 10, 'NJPISFS['),
    '2': (-10, 10, 'LKLJMHNGPFTFVGWHXJXLWNUQK[Y['),
    '3': (-10, 10, 'MFXFRNUNWOXPYSYUXXVZS[P[MZLYKW'),
    '4': (-10, 10, 'UFKTZT RUFU['),
    '5': (-10, 10, 'WFMFLOMNPMSMVNXPYSYUXXVZS[P[MZLYKW'),
    '6': (-10, 10, 'XIWGTFRFOGMJLOLTMXOZR[S[VZXXYUYTXQVOSNRNOOMQLT'),
    '7': (-10, 10, 'YFO[ RKFYF'),
    '8': (-10, 10, 'PFMGLILKMMONSOVPXRYTYWXYWZT[P[MZLYKWKTLRNPQOUNWMXKXIWGTFPF'),
    '9': (-10, 10, 'XMWPURRSQSNRLPKMKLLINGQFRFUGWIXMXRWWUZR[P[MZLX'),
    ':': (-4, 4, 'ROQPRQSPRO RRVQWRXSWRV'),
    ';': (-4, 4, 'ROQPRQSPRO RSWRXQWRVSWSYQ['),
    '<': (-12, 12, 'ZIJRZ['),
    '=': (-13, 13, 'IO[O RIU[U'),
    '>': (-12, 12, 'JIZRJ['),
    '?': (-9, 9, 'LKLJMHNGPFTFVGWHXJXLWNVORQRT RRYQZR[SZRY'),
    '@': (-13, 14, 'WNVLTKQKOLNMMPMSNUPVSVUUVS RQKOMNPNSOUPV RWKVSVUXVZV\\T]Q]O\\L[JYHWGTFQFNGLHJJILHOHRIUJWLYNZQ[T[WZYYZX RXKWSWUXV'),
    'A': (-9, 9, 'RFJ[ RRFZ[ RMTWT'),
    'B': (-11, 10, 'KFK[ RKFTFWGXHYJYLXNWOTP RKPTPWQXRYTYWXYWZT[K['),
    'C': (-10, 11, 'ZKYIWGUFQFOGMILKKNKSLVMXOZQ[U[WZYXZV'),
    'D': (-11, 10, 'KFK[ RKFRFUGWIXKYNYSXVWXUZR[K['),
    'E': (-10, 9, 'LFL[ RLFYF RLPTP RL[Y['),
    'F': (-10, 8, 'LFL[ RLFYF RLPTP'),
    'G': (-10, 11, 'ZKYIWGUFQFOGMILKKNKSLVMXOZQ[U[WZYXZVZS RUSZS'),
    'H': (-11, 11, 'KFK[ RYFY[ RKPYP'),
    'I': (-4, 4, 'RFR['),
    'J': (-8, 8, 'VFVVUYTZR[P[NZMYLVLT'),
    'K': (-11, 10, 'KFK[ RYFKT RPOY['),
    'L': (-10, 7, 'LFL[ RL[X['),
    'M': (-12, 12, 'JFJ[ RJFR[ RZFR[ RZFZ['),
    'N': (-11, 11, 'KFK[ RKFY[ RYFY['),
    'O': (-11, 11, 'PFNGLIKKJNJSKVLXNZP[T[VZXXYVZSZNYKXIVGTFPF'),
    'P': (-11, 10, 'KFK[ RKFTFWGXHYJYMXOWPTQKQ'),
    'Q': (-11, 11, 'PFNGLIKKJNJSKVLXNZP[T[VZXXYVZSZNYKXIVGTFPF RSWY]'),
    'R': (-11, 10, 'KFK[ RKFTFWGXHYJYLXNWOTPKP RRPY['),
    'S': (-10, 10, 'YIWGTFPFMGKIKKLMMNOOUQWRXSYUYXWZT[P[MZKX'),
    'T': (-8, 8, 'RFR[ RKFYF'),
    'U': (-11, 11, 'KFKULXNZQ[S[VZXXYUYF'),
    'V': (-9, 9, 'JFR[ RZFR['),
    'W': (-12, 12, 'HFM[ RRFM[ RRFW[ R\\FW['),
    'X': (-10, 10, 'KFY[ RYFK['),
    'Y': (-9, 9, 'JFRPR[ RZFRP'),
    'Z': (-10, 10, 'YFK[ RKFYF RK[Y['),
    '[': (-7, 7, 'OBOb RPBPb ROBVB RObVb'),
    '\\': (-7, 7, 'KFY^'),
    ']': (-7, 7, 'TBTb RUBUb RNBUB RNbUb'),
    '^': (-8, 8, 'RDJR RRDZR'),
    '_': (-9, 9, 'Ib[b'),
    '`': (-4, 4, 'SKQMQORPSORNQO'),
    'a': (-9, 10, 'XMX[ RXPVNTMQMONMPLSLUMXOZQ[T[VZXX'),
    'b': (-10, 9, 'LFL[ RLPNNPMSMUNWPXSXUWXUZS[P[NZLX'),
    'c': (-9, 9, 'XPVNTMQMONMPLSLUMXOZQ[T[VZXX'),
    'd': (-9, 10, 'XFX[ RXPVNTMQMONMPLSLUMXOZQ[T[VZXX'),
    'e': (-9, 9, 'LSXSXQWOVNTMQMONMPLSLUMXOZQ[T[VZXX'),
    'f': (-5, 7, 'WFUFSGRJR[ ROMVM'),
    'g': (-9, 10, 'XMX]W`VaTbQbOa RXPVNTMQMONMPLSLUMXOZQ[T[VZXX'),
    'h': (-9, 10, 'MFM[ RMQPNRMUMWNXQX['),
    'i': (-4, 4, 'QFRGSFREQF RRMR['),
    'j': (-5, 5, 'RFSGTFSERF RSMS^RaPbNb'),
    'k': (-9, 8, 'MFM[ RWMMW RQSX['),
    'l': (-4, 4, 'RFR['),
    'm': (-15, 15, 'GMG[ RGQJNLMOMQNRQR[ RRQUNWMZM\\N]Q]['),
    'n': (-9, 10, 'MMM[ RMQPNRMUMWNXQX['),
    'o': (-9, 10, 'QMONMPLSLUMXOZQ[T[VZXXYUYSXPVNTMQM'),
    'p': (-10, 9, 'LMLb RLPNNPMSMUNWPXSXUWXUZS[P[NZLX'),
    'q': (-9, 10, 'XMXb RXPVNTMQMONMPLSLUMXOZQ[T[VZXX'),
    'r': (-7, 6, 'OMO[ ROSPPRNTMWM'),
    's': (-8, 9, 'XPWNTMQMNNMPNRPSUTWUXWXXWZT[Q[NZMX'),
    't': (-5, 7, 'RFRWSZU[W[ ROMVM'),
    'u': (-9, 10, 'MMMWNZP[S[UZXW RXMX['),
    'v': (-8, 8, 'LMR[ RXMR['),
    'w': (-11, 11, 'JMN[ RRMN[ RRMV[ RZMV['),
    'x': (-8, 9, 'MMX[ RXMM['),
    'y': (-8, 8, 'LMR[ RXMR[P_NaLbKb'),
    'z': (-8, 9, 'XMM[ RMMXM RM[X['),
    '{': (-7, 7, 'TBRCQDPFPHQJRKSMSOQQ RRCQEQGRISJTLTNSPORSTTVTXSZR[Q]Q_Ra RQSSUSWRYQZP\\P^Q`RaTb'),
    '|': (-4, 4, 'RBRb'),
    '}': (-7, 7, 'PBRCSDTFTHSJRKQMQOSQ RRCSESGRIQJPLPNQPURQTPVPXQZR[S]S_Ra RSSQUQWRYSZT\\T^S`RaPb'),
    '~': (-12, 12, 'IUISJPLONOPPTSVTXTZS[Q RISJQLPNPPQTTVUXUZT[Q[O'),
    '\x7f': (-8, 8, 'JFJ[K[KFLFL[M[MFNFN[O[OFPFP[Q[QFRFR[S[SFTFT[U[UFVFV[W[WFXFX[Y[YFZFZ['),
}

GREEK = {
    'alpha': (-10, 11, 'QMONMPLRKUKXLZN[P[RZUWWTYPZM RQMSMTNUPWXXZY[Z['),
    'beta': (-9, 10, 'UFSGQIOMNPMTLZKb RUFWFYHYKXMWNUORO RROTPVRWTWWVYUZS[Q[OZNYMV'),
    'gamma': (-9, 10, 'JPLNNMOMQNROSRSVR[ RZMYPXRR[P_Ob'),
    'delta': (-9, 9, 'TMQMONMPLSLVMYNZP[R[TZVXWUWRVOTMRKQIQGRFTFVGXI'),
    'epsilon': (-8, 8, 'WOVNTMQMONOPPRSS RSSOTMVMXNZP[S[UZWX'),
    'zeta': (-8, 7, 'TFRGQHQIRJUKXK RXKTMQONRMUMWNYP[S]T_TaSbQbP`'),
    'eta': (-10, 10, 'IQJOLMNMONOPNTL[ RNTPPRNTMVMXOXRWWTb'),
    'theta': (-11, 10, 'HQIOKMMMNNNPMUMXNZO[Q[SZUWVUWRXMXJWGUFSFRHRJSMUPWRZT'),
    'iota': (-6, 5, 'RMPTOXOZP[R[TYUW'),
    'kappa': (-9, 9, 'OMK[ RYNXMWMUNQROSNS RNSPTQUSZT[U[VZ'),
    'lambda': (-8, 8, 'KFMFOGPHX[ RRML['),
    'mu': (-10, 11, 'OMIb RNQMVMYO[Q[SZUXWT RYMWTVXVZW[Y[[Y\\W'),
    'nu': (-9, 9, 'LMOMNSMXL[ RYMXPWRUURXOZL['),
    'xi': (-8, 8, 'TFRGQHQIRJUKXK RUKRLPMOOOQQSTTVT RTTPUNVMXMZO\\S^T_TaRbPb'),
    'omicron': (-8, 9, 'RMPNNPMSMVNYOZQ[S[UZWXXUXRWOVNTMRM'),
    'pi': (-11, 11, 'PML[ RUMVSWXX[ RIPKNNM[M'),
    'rho': (-9, 9, 'MSMVNYOZQ[S[UZWXXUXRWOVNTMRMPNNPMSIb'),
    'sigma': (-9, 11, '[MQMONMPLSLVMYNZP[R[TZVXWUWRVOUNSM'),
    'tau': (-10, 10, 'SMP[ RJPLNOMZM'),
    'upsilon': (-10, 10, 'IQJOLMNMONOPMVMYO[Q[TZVXXTYPYM'),
    'phi': (-11, 11, 'ONMOKQJTJWKYLZN[Q[TZWXYUZRZOXMVMTORSPXMb'),
    'chi': (-9, 9, 'KMMMOOU`WbYb RZMYOWRM]K`Jb'),
    'psi': (-12, 11, 'VFNb RGQHOJMLMMNMPLULXMZO[Q[TZVXXUZP[M'),
    'omega': (-12, 11, 'NMLNJQITIWJZK[M[OZQW RRSQWRZS[U[WZYWZTZQYNXM'),
    'Alpha': (-9, 9, 'RFJ[ RRFZ[ RMTWT'),
    'Beta': (-11, 10, 'KFK[ RKFTFWGXHYJYLXNWOTP RKPTPWQXRYTYWXYWZT[K['),
    'Gamma': (-10, 7, 'LFL[ RLFXF'),
    'Delta': (-9, 9, 'RFJ[ RRFZ[ RJ[Z['),
    'Epsilon': (-10, 9, 'LFL[ RLFYF RLPTP RL[Y['),
    'Zeta': (-10, 10, 'YFK[ RKFYF RK[Y['),
    'Eta': (-11, 11, 'KFK[ RYFY[ RKPYP'),
    'Theta': (-11, 11, 'PFNGLIKKJNJSKVLXNZP[T[VZXXYVZSZNYKXIVGTFPF ROPUP'),
    'Iota': (-4, 4, 'RFR['),
    'Kappa': (-11, 10, 'KFK[ RYFKT RPOY['),
    'Lambda': (-9, 9, 'RFJ[ RRFZ['),
    'Mu': (-12, 12, 'JFJ[ RJFR[ RZFR[ RZFZ['),
    'Nu': (-11, 11, 'KFK[ RKFY[ RYFY['),
    'Xi': (-9, 9, 'KFYF ROPUP RK[Y['),
    'Omicron': (-11, 11, 'PFNGLIKKJNJSKVLXNZP[T[VZXXYVZSZNYKXIVGTFPF'),
    'Pi': (-11, 11, 'KFK[ RYFY[ RKFYF'),
    'Rho': (-11, 10, 'KFK[ RKFTFWGXHYJYMXOWPTQKQ'),
    'Sigma': (-9, 9, 'KFRPK[ RKFYF RK[Y['),
    'Tau': (-8, 8, 'RFR[ RKFYF'),
    'Upsilon': (-9, 9, 'KKKILGMFOFPGQIRMR[ RYKYIXGWFUFTGSIRM'),
    'Phi': (-10, 10, 'RFR[ RPKMLLMKOKRLTMUPVTVWUXTYRYOXMWLTKPK'),
    'Chi': (-10, 10, 'KFY[ RK[YF'),
    'Psi': (-11, 11, 'RFR[ RILJLKMLQMSNTQUSUVTWSXQYMZL[L'),
    'Omega': (-10, 10, 'K[O[LTKPKLLINGQFSFVGXIYLYPXTU[Y['),
}


# ---- glyphs ----

def glyph_strokes(enc: str) -> list[list[tuple[float, float]]]:
    out = []
    for part in enc.split(" R"):
        pts = [(ord(part[i]) - 82, ord(part[i + 1]) - 82) for i in range(0, len(part) - 1, 2)]
        if pts:
            out.append(pts)
    return out


def _lin(a: float, b: float, n: int) -> list[float]:
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def _arc(cx: float, cy: float, rx: float, ry: float, a0: float, a1: float, n: int = 17) -> list[tuple[float, float]]:
    """Points of an elliptic arc, angles in radians with y down (π/2 is the bottom)."""
    return [(cx + rx * math.cos(t), cy + ry * math.sin(t)) for t in _lin(a0, a1, n)]


def _wave(y: float, half: float = 9) -> list[tuple[float, float]]:
    """One period of a wave, ∼, centred on (0, y)."""
    return [(-half + 2 * half * i / 16, y - 2 * math.sin(2 * math.pi * i / 16)) for i in range(17)]


def synthetic(name: str) -> tuple[float, float, list[list[tuple[float, float]]]] | None:
    """Glyphs the two fonts lack, in the fonts' units (y down, base line 9, x height about -5)."""
    if name == "infty":
        t = _lin(0, 2 * math.pi, 41)
        return -10, 10, [[(7 * math.sin(s), 2 - 3.5 * math.sin(2 * s)) for s in t]]
    if name == "pm":
        return -8, 8, [[(0, -5), (0, 5)], [(-6, 0), (6, 0)], [(-6, 8), (6, 8)]]
    if name == "times":
        return -9, 9, [[(-6, -6), (6, 6)], [(6, -6), (-6, 6)]]
    if name == "cdot":
        return -4, 4, [[(-0.8, 2), (0.8, 2)], [(0, 1.2), (0, 2.8)]]
    if name in ("le", "leq"):
        return -10, 10, [[(7, -9), (-7, -3), (7, 3)], [(-7, 8), (7, 8)]]
    if name in ("ge", "geq"):
        return -10, 10, [[(-7, -9), (7, -3), (-7, 3)], [(-7, 8), (7, 8)]]
    if name in ("to", "rightarrow"):
        return -12, 12, [[(-9, 0), (9, 0)], [(4, -4.5), (9, 0), (4, 4.5)]]
    if name == "sqrt":
        return -9, 7, [[(-8, 2), (-5, 0), (0, 9), (6, -14)]]
    if name == "neq":
        return -13, 13, [[(-9, -3), (9, -3)], [(-9, 3), (9, 3)], [(4, -8), (-4, 8)]]
    if name == "in":                                   # an arc open to the right, with a bar through its middle
        return -10, 10, [[(8, -7)] + _arc(1, 0, 7, 7, -math.pi / 2, -3 * math.pi / 2) + [(8, 7)], [(-6, 0), (8, 0)]]
    if name == "subset":
        return -10, 10, [[(9, -7)] + _arc(1, 0, 8, 7, -math.pi / 2, -3 * math.pi / 2) + [(9, 7)]]
    if name == "subseteq":
        return -10, 10, [[(9, -10)] + _arc(1, -3, 8, 7, -math.pi / 2, -3 * math.pi / 2) + [(9, 4)], [(-7, 8.5), (9, 8.5)]]
    if name == "cup":
        return -10, 10, [[(-7, -8)] + _arc(0, 1, 7, 7, math.pi, 0) + [(7, -8)]]
    if name == "cap":
        return -10, 10, [[(-7, 8)] + _arc(0, -1, 7, 7, -math.pi, 0) + [(7, 8)]]
    if name in ("ldots", "dots", "cdots"):
        y = 8 if name != "cdots" else 2
        return -9, 9, [[(x - 0.8, y), (x + 0.8, y)] for x in (-5, 0, 5)]
    if name == "forall":
        return -8, 8, [[(-6, -12), (0, 9), (6, -12)], [(-3.5, -2), (3.5, -2)]]
    if name == "exists":
        return -7, 7, [[(-5, -12), (5, -12), (5, 9), (-5, 9)], [(-4, -1.5), (5, -1.5)]]
    if name == "partial":
        t = _lin(-0.6, 2 * math.pi, 30)
        return -7, 7, [[(-1 + 4 * math.cos(s), 5 + 4 * math.sin(s)) for s in t] + [(1, -6), (-3, -11)]]
    if name == "approx":
        return -13, 13, [_wave(-3), _wave(3)]
    return EXTRA.get(name)


# ---- glyphs the text tool needs: what Lean's input method commonly produces, on the math axis y = 0 ----

def _mirror(g):
    l, r, sts = g
    return -r, -l, [[(-x, y) for x, y in st] for st in sts]


def _scale(g, f: float, cy: float = 0):
    l, r, sts = g
    return l * f, r * f, [[(x * f, cy + (y - cy) * f) for x, y in st] for st in sts]


def _with(g, *extra):
    l, r, sts = g
    return l, r, sts + [list(e) for e in extra]


def _roman(ch: str):
    l, r, enc = ROMAN[ch]
    return l, r, glyph_strokes(enc)


def _greek(name: str):
    l, r, enc = GREEK[name]
    return l, r, glyph_strokes(enc)


def _double(ch: str, x: float, y0: float, y1: float):
    """A blackboard-bold capital: the Roman capital with a second stroke beside its stem."""
    return _with(_roman(ch), [(x, y0), (x, y1)])


SLASH = [(4, -11), (-4, 11)]          # the stroke through a negated relation


def _extra() -> dict:
    g = {}
    to = synthetic("to")
    g["leftarrow"] = _mirror(to)
    g["leftrightarrow"] = (-14, 14, [[(-11, 0), (11, 0)], [(6, -4.5), (11, 0), (6, 4.5)], [(-6, -4.5), (-11, 0), (-6, 4.5)]])
    g["Rightarrow"] = (-12, 12, [[(-9, -2.5), (6, -2.5)], [(-9, 2.5), (6, 2.5)], [(3, -7), (9, 0), (3, 7)]])
    g["Leftarrow"] = _mirror(g["Rightarrow"])
    g["Leftrightarrow"] = (-14, 14, [[(-8, -2.5), (8, -2.5)], [(-8, 2.5), (8, 2.5)], [(5, -7), (11, 0), (5, 7)], [(-5, -7), (-11, 0), (-5, 7)]])
    g["mapsto"] = _with(to, [(-9, -4.5), (-9, 4.5)])
    g["uparrow"] = (-7, 7, [[(0, 9), (0, -12)], [(-4.5, -7), (0, -12), (4.5, -7)]])
    g["downarrow"] = (-7, 7, [[(0, -12), (0, 9)], [(-4.5, 4), (0, 9), (4.5, 4)]])
    g["longrightarrow"] = (-17, 17, [[(-14, 0), (14, 0)], [(9, -4.5), (14, 0), (9, 4.5)]])
    g["wedge"] = (-10, 10, [[(-7, 8), (0, -8), (7, 8)]])
    g["vee"] = (-10, 10, [[(-7, -8), (0, 8), (7, -8)]])
    g["neg"] = (-11, 11, [[(-8, -2), (8, -2), (8, 4)]])
    g["top"] = (-10, 10, [[(-7, -12), (7, -12)], [(0, -12), (0, 9)]])
    g["bot"] = (-10, 10, [[(0, -12), (0, 9)], [(-7, 9), (7, 9)]])
    g["vdash"] = (-9, 10, [[(-6, -12), (-6, 9)], [(-6, -1.5), (7, -1.5)]])
    g["emptyset"] = (-10, 10, [_arc(0, -1.5, 6, 8.5, 0, 2 * math.pi, 33), [(-7, 9), (7, -12)]])
    g["ni"] = _mirror(synthetic("in"))
    g["notin"] = _with(synthetic("in"), SLASH)
    g["supset"] = _mirror(synthetic("subset"))
    g["supseteq"] = _mirror(synthetic("subseteq"))
    g["nsubset"] = _with(synthetic("subset"), SLASH)
    g["nsubseteq"] = _with(synthetic("subseteq"), SLASH)
    g["nleq"] = _with(synthetic("le"), SLASH)
    g["ngeq"] = _with(synthetic("ge"), SLASH)
    g["sqcap"] = (-10, 10, [[(-7, 8), (-7, -8), (7, -8), (7, 8)]])
    g["sqcup"] = (-10, 10, [[(-7, -8), (-7, 8), (7, 8), (7, -8)]])
    g["bigcup"] = _scale(synthetic("cup"), 1.35)
    g["bigcap"] = _scale(synthetic("cap"), 1.35)
    g["setminus"] = (-9, 9, [[(-6, -10), (6, 10)]])
    g["Nbb"] = _double("N", -3, -6, 9)
    g["Rbb"] = _double("R", -3, -12, 9)
    g["Bbb"] = _double("B", -3, -12, 9)
    g["Zbb"] = _with(_roman("Z"), [(7, -6), (-3, 9)])
    lq = min(x for st in _roman("Q")[2] for x, _ in st)
    g["Qbb"] = _double("Q", lq + 4, -7, 4)
    lc = min(x for st in _roman("C")[2] for x, _ in st)
    g["Cbb"] = _double("C", lc + 4, -7, 4)
    g["sum"] = _scale(_greek("Sigma"), 1.3, cy=-1.5)
    g["prod"] = _scale(_greek("Pi"), 1.3, cy=-1.5)
    g["int"] = (-7, 7, [[(5, -13), (4, -14.5), (2.5, -15), (1, -14), (0.5, -11), (0, 0), (-0.5, 11), (-1, 14), (-2.5, 15), (-4, 14.5), (-5, 13)]])
    g["circ"] = (-6, 6, [_arc(0, 0, 3, 3, 0, 2 * math.pi, 21)])
    g["bullet"] = (-5, 5, [_arc(0, 0, r, r, 0, 2 * math.pi, 15) for r in (2, 1.2, 0.5)])
    g["mid"] = (-5, 5, [[(0, -12), (0, 12)]])
    g["nmid"] = _with(g["mid"], [(3, -5), (-3, 5)])
    g["parallel"] = (-7, 7, [[(-2.5, -12), (-2.5, 12)], [(2.5, -12), (2.5, 12)]])
    g["lfloor"] = (-7, 7, [[(-2, -16), (-2, 16), (4, 16)]])
    g["rfloor"] = _mirror(g["lfloor"])
    g["lceil"] = (-7, 7, [[(4, -16), (-2, -16), (-2, 16)]])
    g["rceil"] = _mirror(g["lceil"])
    g["langle"] = (-7, 7, [[(4, -16), (-3, 0), (4, 16)]])
    g["rangle"] = _mirror(g["langle"])
    g["llbracket"] = (-8, 8, [[(-4, -16), (-4, 16)], [(-1, -16), (-1, 16)], [(-4, -16), (4, -16)], [(-4, 16), (4, 16)]])
    g["rrbracket"] = _mirror(g["llbracket"])
    circle = _arc(0, 0, 7, 7, 0, 2 * math.pi, 29)
    g["oplus"] = (-10, 10, [circle, [(-7, 0), (7, 0)], [(0, -7), (0, 7)]])
    g["otimes"] = (-10, 10, [circle, [(-5, -5), (5, 5)], [(5, -5), (-5, 5)]])
    g["nabla"] = (-10, 10, [[(-7, -12), (7, -12), (0, 9), (-7, -12)]])
    g["ell"] = (-6, 6, [[(-4, 6), (1, -2), (3, -8), (2.5, -11.5), (0.5, -12), (-1, -9), (-1.5, -2), (-1, 5), (0.5, 8.5), (2.5, 9), (4, 7.5)]])
    g["prime"] = (-4, 3, [[(2, -14), (-1, -7)]])
    g["qed"] = (-8, 8, [[(-5, y), (5, y)] for y in _lin(-1, 9, 9)] + [[(-5, -1), (-5, 9)], [(5, -1), (5, 9)]])
    g["sim"] = (-13, 13, [_wave(0)])
    g["simeq"] = (-13, 13, [_wave(-3), [(-9, 4), (9, 4)]])
    g["cong"] = (-13, 13, [_wave(-6), [(-9, 0), (9, 0)], [(-9, 5), (9, 5)]])
    g["equiv"] = (-13, 13, [[(-9, -5), (9, -5)], [(-9, 0), (9, 0)], [(-9, 5), (9, 5)]])
    g["div"] = (-12, 12, [[(-8, 0), (8, 0)], [(0, -5.8), (0, -4.2)], [(0, 4.2), (0, 5.8)]])
    g["ll"] = (-11, 13, [[(2, -7), (-6, 0), (2, 7)], [(9, -7), (1, 0), (9, 7)]])
    g["gg"] = _mirror(g["ll"])
    g["deg"] = (-5, 5, [_arc(0, -10, 2.5, 2.5, 0, 2 * math.pi, 15)])
    g["nexists"] = _with(synthetic("exists"), [(4, -15), (-4, 12)])
    s = _scale(_roman("S"), 0.55, cy=-1.5)[2]                      # §: two small S overlapping
    g["section"] = (-7, 7, [[(x, y - 4) for x, y in st] for st in s] + [[(x, y + 4) for x, y in st] for st in s])
    return g


EXTRA: dict = {}
EXTRA.update(_extra())

UPRIGHT = ("log", "ln", "sin", "cos", "tan", "exp", "lim", "max", "min", "sup", "inf", "det", "arctan", "arcsin", "arccos",
           "sinh", "cosh", "tanh", "mod", "gcd", "deg", "ker", "dim", "hom", "arg", "Pr", "limsup", "liminf", "lcm", "sec",
           "csc", "cot", "coth", "lg")
UNICODE = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta", "η": "eta", "θ": "theta",
           "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma",
           "τ": "tau", "υ": "upsilon", "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega", "Γ": "Gamma", "Δ": "Delta",
           "Θ": "Theta", "Λ": "Lambda", "Ξ": "Xi", "Π": "Pi", "Σ": "Sigma", "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega",
           "∞": "infty", "±": "pm", "×": "times", "·": "cdot", "≤": "le", "≥": "ge", "→": "to", "√": "sqrt", "≠": "neq",
           "≈": "approx", "∈": "in", "⊂": "subset", "⊆": "subseteq", "∪": "cup", "∩": "cap", "…": "ldots",
           "∀": "forall", "∃": "exists", "∂": "partial",
           # the text tool's
           "←": "leftarrow", "↔": "leftrightarrow", "⇒": "Rightarrow", "⇐": "Leftarrow", "⇔": "Leftrightarrow", "↦": "mapsto",
           "↑": "uparrow", "↓": "downarrow", "⟶": "longrightarrow", "∧": "wedge", "∨": "vee", "¬": "neg", "⊤": "top", "⊥": "bot",
           "⊢": "vdash", "∅": "emptyset", "∋": "ni", "∉": "notin", "⊃": "supset", "⊇": "supseteq", "⊄": "nsubset",
           "⊈": "nsubseteq", "≰": "nleq", "≱": "ngeq", "⊓": "sqcap", "⊔": "sqcup", "⋃": "bigcup", "⋂": "bigcap", "∖": "setminus",
           "ℕ": "Nbb", "ℤ": "Zbb", "ℚ": "Qbb", "ℝ": "Rbb", "ℂ": "Cbb", "𝔹": "Bbb", "∑": "sum", "∏": "prod", "∫": "int",
           "∘": "circ", "•": "bullet", "∣": "mid", "∤": "nmid", "‖": "parallel", "⌊": "lfloor", "⌋": "rfloor", "⌈": "lceil",
           "⌉": "rceil", "⟨": "langle", "⟩": "rangle", "⟦": "llbracket", "⟧": "rrbracket", "⊕": "oplus", "⊗": "otimes",
           "∇": "nabla", "ℓ": "ell", "′": "prime", "∎": "qed", "∼": "sim", "≃": "simeq", "≅": "cong", "≡": "equiv", "÷": "div",
           "≪": "ll", "≫": "gg", "°": "deg", "∄": "nexists", "§": "section",
           "Α": "Alpha", "Β": "Beta", "Ε": "Epsilon", "Ζ": "Zeta", "Η": "Eta", "Ι": "Iota", "Κ": "Kappa", "Μ": "Mu", "Ν": "Nu",
           "Ο": "Omicron", "Ρ": "Rho", "Τ": "Tau", "Υ": "Upsilon", "Χ": "Chi", "ο": "omicron",
           "ϕ": "phi", "ϑ": "theta", "ϵ": "epsilon", "ϱ": "rho", "ς": "sigma"}
PLAIN = {"−": "-", "–": "-", "—": "-", "\u00a0": " ", "\u2009": " ", "’": "'", "‘": "'", "“": '"', "”": '"'}
TOFU = (-7, 7, [[(-5, -12), (5, -12), (5, 9), (-5, 9), (-5, -12)]])     # a character with no glyph, in typed text


def known(tok: str) -> bool:
    """Whether a token (a character or a TeX command name) has a glyph of its own."""
    return tok in GREEK or synthetic(tok) is not None or (len(tok) == 1 and tok in ROMAN)


def glyph(tok: str, missing=None):
    """(left, right, strokes) for one token: a character or a TeX command name. An unknown one is `missing`, by default
    the question mark a label has always drawn."""
    if tok in GREEK:
        l, r, enc = GREEK[tok]
        return l, r, glyph_strokes(enc)
    syn = synthetic(tok)
    if syn:
        return syn
    if len(tok) == 1 and tok in ROMAN:
        l, r, enc = ROMAN[tok]
        return l, r, glyph_strokes(enc)
    if missing is not None:
        return missing
    l, r, enc = ROMAN["?"]
    return l, r, glyph_strokes(enc)


# ---- tokens: (kind, glyph, (start, end) in the source); kind is 'g', '^', '_', '{', '}', '\n', or 'frac' and 'sqrt',
# which take the arguments after them ----

_COMMAND = re.compile(r"\\([A-Za-z]+|.)")


STRUCT = {"frac": "frac", "dfrac": "frac", "tfrac": "frac", "sqrt": "sqrt"}     # laid out in two dimensions, in $…$

# Over or under their argument, laid out as a root is, not drawn as a missing glyph's box.
ACCENT = {"hat": "hat", "widehat": "widehat", "tilde": "tilde", "widetilde": "widetilde", "bar": "bar",
          "overline": "overline", "vec": "vec", "overrightarrow": "overrightarrow", "dot": "dot", "ddot": "ddot",
          "check": "check", "breve": "breve", "acute": "acute", "grave": "grave", "mathring": "ring",
          "underline": "underline"}
COMBINING = {"́": "acute", "̀": "grave", "̂": "hat", "̃": "tilde", "̈": "ddot", "̄": "bar",
             "̌": "check", "̆": "breve", "̊": "ring", "̇": "dot", "̧": "cedilla"}
# Another name of a glyph there is, or a character
ALIAS = {"varepsilon": "epsilon", "varphi": "phi", "vartheta": "theta", "varrho": "rho", "varsigma": "sigma",
         "varpi": "pi", "varkappa": "kappa", "ne": "neq", "iff": "Leftrightarrow", "implies": "Rightarrow",
         "impliedby": "Leftarrow", "gets": "leftarrow", "longleftarrow": "leftarrow", "Longrightarrow": "Rightarrow",
         "Longleftarrow": "Leftarrow", "Longleftrightarrow": "Leftrightarrow", "longleftrightarrow": "leftrightarrow",
         "longmapsto": "mapsto", "hookrightarrow": "to", "land": "wedge", "lor": "vee", "lnot": "neg",
         "leqslant": "le", "geqslant": "ge", "leqq": "le", "geqq": "ge", "perp": "bot", "ast": "*", "star": "*",
         "colon": ":", "vert": "|", "lvert": "|", "rvert": "|", "Vert": "parallel", "lVert": "parallel",
         "rVert": "parallel", "|": "parallel", "lbrace": "{", "rbrace": "}", "lbrack": "[", "rbrack": "]",
         "varnothing": "emptyset", "cdotp": "cdot", "centerdot": "cdot", "dotsc": "ldots", "dotso": "ldots",
         "dotsb": "cdots", "dotsm": "cdots", "dotsi": "cdots", "smallsetminus": "setminus", "backslash": "\\",
         "owns": "ni", "lt": "<", "gt": ">", "S": "section", "textbackslash": "\\"}
SPACE = (",", ";", ":", ">", " ", "quad", "qquad", "enspace", "thinspace", "medspace", "thickspace", "\\")
# Font, size and spacing commands: what they apply to is drawn as it is
DROP = ("left", "right", "mathrm", "text", "operatorname", "displaystyle", "mathit", "textstyle", "scriptstyle",
        "mathbf", "mathcal", "boldsymbol", "bm", "mathsf", "mathtt", "mathfrak", "mathscr", "textbf", "textit",
        "textrm", "textsf", "texttt", "textup", "emph", "mbox", "hbox", "mathnormal", "pmb", "big", "Big", "bigg",
        "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl", "Biggr", "bigm", "Bigm", "middle",
        "limits", "nolimits", "nonumber", "notag", "underbrace", "overbrace", "mathop", "mathbin", "mathrel",
        "mathord", "substack", "ensuremath", "mathclap", "smash", "rlap", "llap", "!", "negthinspace", "boxed")
DROP_ARG = ("begin", "end", "label", "tag", "hspace", "vspace", "phantom", "hphantom", "vphantom")     # with their {…}
BB = ("mathbb", "Bbb", "mathds")


def _bb_glyphs() -> dict:
    """A blackboard-bold capital for every Roman capital whose first stroke is its stem; the others stay as they are."""
    out = {}
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if f"{ch}bb" in EXTRA:
            continue
        sts = _roman(ch)[2]
        (x0, y0), (x1, y1) = sts[0][0], sts[0][-1]
        if len(sts[0]) == 2 and x0 == x1:
            out[f"{ch}bb"] = _double(ch, x0 + 3, min(y0, y1), max(y0, y1))
    return out


EXTRA.update(_bb_glyphs())


def _resolve(name: str) -> str:
    return ALIAS.get(name, name)


def _command(name: str, span, math: bool = True) -> list:
    if math and name in STRUCT:
        return [(STRUCT[name], name, span)]
    if math and name in ACCENT:
        return [("accent", ACCENT[name], span)]
    if name in UPRIGHT:
        return [("g", ch, span) for ch in name]
    if name in SPACE:
        return [("g", " ", span)]
    if name == "bmod":
        return [("g", ch, span) for ch in " mod "]
    if name in DROP:
        return []
    return [("g", _resolve(name), span)]


def _braced(s: str, j: int, end: int) -> tuple[int, int, int]:
    """The argument of a command at s[j:]: (start, end, next) of a {…}'s inside or of one character; spaces skipped."""
    while j < end and s[j] == " ":
        j += 1
    if j >= end:
        return j, j, j
    if s[j] != "{":
        return j, j + 1, j + 1
    depth = 0
    for k in range(j, end):
        depth += {"{": 1, "}": -1}.get(s[k], 0)
        if depth == 0:
            return j + 1, k, k + 1
    return j + 1, end, end


def _char(c: str, span) -> list:
    """One character's tokens: its glyph; else its compatibility form (𝕜 is k), else its base letter under its accent
    (é is e with an acute), else itself, to be drawn as a box."""
    c2 = PLAIN.get(c, c)
    name = UNICODE.get(c2, c2)
    if known(name):
        return [("g", name, span)]
    n = unicodedata.normalize("NFKC", c2)
    if n != c2 and n and all(known(UNICODE.get(x, x)) for x in n):
        return [("g", UNICODE.get(x, x), span) for x in n]
    d = unicodedata.normalize("NFD", c2)
    if len(d) == 2 and known(d[0]) and d[1] in COMBINING:
        return [("accent", COMBINING[d[1]], span), ("g", d[0], span)]
    return [("g", name, span)]


def tex_tokens(s: str, start: int = 0, end: int | None = None) -> list:
    """A label's tokens, a TeX subset: ^ _ { } and commands; `$` is dropped, `&` is a space."""
    out: list = []
    i, end = start, len(s) if end is None else end
    while i < end:
        c = s[i]
        if c == "\\":
            m = _COMMAND.match(s, i)
            if not m:                          # a backslash at the very end
                out.append(("g", c, (i, i + 1)))
                i += 1
                continue
            name, j = m.group(1), m.end()
            if name in BB:
                a, b, j = _braced(s, j, end)
                if s[a:b].isalnum():
                    out += [("g", f"{ch}bb" if f"{ch}bb" in EXTRA else ch, (i, j)) for ch in s[a:b]]
                else:
                    out += tex_tokens(s, a, b)
            elif name in ("pmod", "pod"):
                a, b, j = _braced(s, j, end)
                out += [("g", ch, (i, a)) for ch in ("(mod " if name == "pmod" else "(")]
                out += tex_tokens(s, a, b) + [("g", ")", (b, j))]
            elif name in DROP_ARG:
                env = _braced(s, j, end)
                j = env[2]
                if name == "begin" and s[env[0]:env[1]] in ("array", "tabular"):
                    j = _braced(s, j, end)[2]                  # its column spec
            else:
                out += _command(name, (i, j))
                if name in ("left", "right") and j < end and s[j] == ".":
                    j += 1
                elif name == "operatorname" and j < end and s[j] == "*":
                    j += 1
                elif name in ACCENT or name in STRUCT or (name in DROP and name.isalpha()):
                    # `\tilde n`, `\mathbf W`: the space is not the argument, nor a space on the page
                    while j < end and s[j] == " ":
                        j += 1
            i = j
            continue
        if c in "^_{}":
            out.append((c, "", (i, i + 1)))
        elif c == "&":
            out.append(("g", " ", (i, i + 1)))
        elif c != "$":
            out += _char(c, (i, i + 1))
        i += 1
    return out


SUBSCRIPTS = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓᵦᵧᵨᵩᵪ", "0123456789+-=()aehijklmnoprstuvxβγρφχ"))
SUPERSCRIPTS = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂᵅᵝᵞᵟᵋᶿᵠᵡ",
                        "0123456789+-=()abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUVWαβγδεθφχ"))


def typed_tokens(source: str) -> list:
    """The text tool's tokens. Outside `$…$` every character is itself (^ _ { } included), a sub- or superscript
    character is its base character set small, and a TeX command with a glyph of its own (pasted LaTeX, `\\forall`)
    is drawn as that glyph; inside `$…$` the label's TeX subset holds. A newline starts a line."""
    out: list = []
    i, n = 0, len(source)
    while i < n:
        c = source[i]
        if c == "\n":
            out.append(("\n", "", (i, i + 1)))
            i += 1
        elif c == "$" and (j := source.find("$", i + 1)) > 0 and "\n" not in source[i + 1:j]:
            out += tex_tokens(source, i + 1, j)        # a formula closes on its own line; a lone dollar is a dollar
            i = j + 1
        elif c == "\\" and (m := _COMMAND.match(source, i)) and m.group(1).isalpha() and (
                known(_resolve(m.group(1))) or m.group(1) in UPRIGHT):
            out += _command(m.group(1), (i, m.end()), math=False)
            i = m.end()
        elif c in SUBSCRIPTS or c in SUPERSCRIPTS:
            sub = c in SUBSCRIPTS
            base = SUBSCRIPTS[c] if sub else SUPERSCRIPTS[c]
            out += [("_" if sub else "^", "", (i, i)), ("g", UNICODE.get(base, base), (i, i + 1))]
            i += 1
        else:
            out += _char(c, (i, i + 1))
            i += 1
    return out


# ---- placing the tokens ----

FRAC = 0.8                        # a fraction's numerator and denominator, set smaller than the text around it
INDEX = 0.55                      # a root's index


def _extent(items: list) -> tuple[float, float]:
    """The lowest and highest y of the items' ink; (0, 0) when there is none."""
    ys = [py for _i, polys in items for p in polys for _px, py in p]
    return (min(ys), max(ys)) if ys else (0.0, 0.0)


def _shifted(items: list, dx: float, dy: float) -> list:
    return [(i, [[(px + dx, py + dy) for px, py in p] for p in polys]) for i, polys in items]


def _argument(toks: list, i: int, b: int) -> tuple[int, int, int]:
    """The argument of a \\frac or \\sqrt starting at toks[i]: (start, end, next): a braced group's inside, or one token."""
    if i >= b or toks[i][0] in ("}", "^", "_"):
        return i, i, i
    if toks[i][0] != "{":
        return i, i + 1, i + 1
    depth = 0
    for j in range(i, b):
        depth += {"{": 1, "}": -1}.get(toks[j][0], 0)
        if depth == 0:
            return i + 1, j, j + 1
    return i + 1, b, b                                 # a group left open runs to the line's end


WIDE = ("widehat", "widetilde", "overline", "overrightarrow", "underline")


def _accent(name: str, body: list, xa: float, xb: float, rs: float, k: float) -> list:
    """The strokes of an accent over (a cedilla and an underline: under) the body's ink, y up; `xa`, `xb` the body's
    advance, used where it has no ink."""
    xs = [px for _i, polys in body for p in polys for px, _ in p]
    x0, x1 = (min(xs), max(xs)) if xs else (xa, xb)
    lo, hi = _extent(body) if xs else (rs, rs + 14 * k)
    cx = (x0 + x1) / 2
    w = max(x1 - x0, 5 * k) if name in WIDE else min(max(x1 - x0, 5 * k), 8 * k)
    l, r, t = cx - w / 2, cx + w / 2, hi + 2.5 * k
    if name in ("hat", "widehat"):
        return [[(l, t), (cx, t + 3.5 * k), (r, t)]]
    if name == "check":
        return [[(l, t + 3.5 * k), (cx, t), (r, t + 3.5 * k)]]
    if name in ("tilde", "widetilde"):
        return [[(l + w * u / 16, t + 1.5 * k + 1.5 * k * math.sin(2 * math.pi * u / 16)) for u in range(17)]]
    if name in ("bar", "overline"):
        return [[(l, t + k), (r, t + k)]]
    if name in ("vec", "overrightarrow"):
        return [[(l, t + 1.5 * k), (r, t + 1.5 * k)], [(r - 2.5 * k, t + 3.5 * k), (r, t + 1.5 * k), (r - 2.5 * k, t - 0.5 * k)]]
    if name in ("dot", "ddot"):
        return [[(px - 0.8 * k, t + k), (px + 0.8 * k, t + k)] for px in ((cx,) if name == "dot" else (cx - 2 * k, cx + 2 * k))]
    if name == "acute":
        return [[(cx - 1.5 * k, t), (cx + 2 * k, t + 4 * k)]]
    if name == "grave":
        return [[(cx + 1.5 * k, t), (cx - 2 * k, t + 4 * k)]]
    if name == "breve":
        return [[(cx + 2.5 * k * math.cos(a), t + 3.5 * k - 2.5 * k * math.sin(a)) for a in _lin(0, math.pi, 13)]]
    if name == "ring":
        return [_arc(cx, t + 2 * k, 1.8 * k, 1.8 * k, 0, 2 * math.pi, 15)]
    if name == "cedilla":
        return [[(cx, lo), (cx, lo - 2 * k), (cx + 1.5 * k, lo - 3 * k), (cx - 1 * k, lo - 4.5 * k)]]
    return [[(x0, lo - 2.5 * k), (x1, lo - 2.5 * k)]]           # underline


def _row(toks: list, a: int, b: int, k0: float, scale0: float, missing, track: float) -> tuple[list, float]:
    """The tokens toks[a:b] of one line: [(token index, polylines)], y up from the base line and x from the row's start,
    and the row's advance. A fraction and a root lay their arguments out as rows of their own, so that
    `$\\sqrt{\\frac{x^2+f(y)^2}{2}}$` is a long √ over a fraction, not a short √ and two arguments side by side."""
    items: list = []
    x = 0.0
    state = [(scale0, 0.0)]                    # a stack of (scale, raise) for ^ _ and braces
    pending = None
    i = a
    while i < b:
        kind, g, _span = toks[i]
        scale, rise = state[-1]
        if kind in ("^", "_"):
            pending = (scale * 0.65, rise + (0.55 if kind == "^" else -0.3) * 21 * k0 * scale)
            i += 1
            continue
        if kind == "{":
            state.append(pending or (scale, rise))
            pending = None
            i += 1
            continue
        if kind == "}":
            if len(state) > 1:
                state.pop()
            i += 1
            continue
        sc, rs = pending if pending else (scale, rise)
        pending = None
        k = k0 * sc
        if kind == "frac":
            n0, n1, nxt = _argument(toks, i + 1, b)
            d0, d1, nxt = _argument(toks, nxt, b)
            num, wn = _row(toks, n0, n1, k0, sc * FRAC, missing, track)
            den, wd = _row(toks, d0, d1, k0, sc * FRAC, missing, track)
            axis, gap, pad, side = rs + 9 * k, 2.5 * k, 1.5 * k, 2 * k     # the bar on the math axis, as = and − are
            w = max(wn, wd) + 2 * pad
            items += _shifted(num, x + side + (w - wn) / 2, axis + gap - _extent(num)[0])
            items += _shifted(den, x + side + (w - wd) / 2, axis - gap - _extent(den)[1])
            items.append((i, [[(x + side, axis), (x + side + w, axis)]]))
            x += w + 2 * side
            i = nxt
            continue
        if kind == "sqrt":
            idx, nxt = [], i + 1
            if nxt < b and toks[nxt][:2] == ("g", "["):          # \\sqrt[n]{…}
                close = next((j for j in range(nxt + 1, b) if toks[j][:2] == ("g", "]")), None)
                if close is not None:
                    idx, wi = _row(toks, nxt + 1, close, k0, sc * INDEX, missing, track)
                    nxt = close + 1
            r0, r1, nxt = _argument(toks, nxt, b)
            body, wb = _row(toks, r0, r1, k0, sc, missing, track)
            lo, hi = _extent(body)
            bottom, top = rs + min(lo, 0) - 1.5 * k, rs + max(hi, 21 * k) + 2.5 * k
            slope = 0.2 * (top - bottom) + 2 * k
            mid = bottom + min(0.45 * (top - bottom), 10 * k)
            xr = x + 1 * k
            if idx:
                xr = x + max(1 * k, wi - 3 * k)
                items += _shifted(idx, xr + 4 * k - wi, mid + 2.5 * k - _extent(idx)[0])
            xb = xr + 6 * k + slope + 2 * k
            items.append((i, [[(xr, mid), (xr + 2.5 * k, mid + 1.5 * k), (xr + 6 * k, bottom), (xr + 6 * k + slope, top),
                               (xb + wb + 1.5 * k, top)]]))
            items += _shifted(body, xb, 0)
            x = xb + wb + 3 * k
            i = nxt
            continue
        if kind == "accent":
            a0, a1, nxt = _argument(toks, i + 1, b)
            body, wb = _row(toks, a0, a1, k0, sc, missing, track)
            body = _shifted(body, x, rs)
            items += body
            items.append((i, _accent(g, body, x, x + wb, rs, k)))
            x += wb
            i = nxt
            continue
        l, r, strokes = glyph(g, missing)
        adv = r - l
        if track != 1.0:
            xs = [px for st in strokes for px, _ in st]
            ink = (max(xs) - min(xs)) if xs else 0
            adv = min(r - l, max((r - l) * track, ink + MIN_GAP))
        shift = (r - l - adv) / 2
        items.append((i, [[(x + (px - l - shift) * k, rs - (py - 9) * k) for px, py in st] for st in strokes if len(st) > 1]))
        x += adv * k
        i += 1
    return items, x


def _lines(toks: list, size: float, missing=None, track: float = 1.0) -> list[tuple[list, float]]:
    """Per line, its row: ([(token index, polylines)], advance), in the fonts' units scaled by size / 21, y up from the
    base line, x from the line's start. `track` below 1 sets the glyphs closer, each centred in its narrower advance,
    but never closer than its ink's width and a small gap."""
    k0 = size / 21.0
    out, a = [], 0
    for j in range(len(toks) + 1):
        if j == len(toks) or toks[j][0] == "\n":
            out.append(_row(toks, a, j, k0, 1.0, missing, track))
            a = j + 1
    return out


def layout(s: str, size: float) -> tuple[list[list[tuple[float, float]]], float]:
    """Polylines of a label with its base line at y = 0 and its left end at x = 0, y up; and its advance width.
    `size` is the height of a capital letter."""
    polys: list = []
    width = 0.0
    for items, width in _lines(tex_tokens(s), size):
        for _i, ps in items:
            polys += ps
    return polys, width


def _dense(p: list, step: float) -> list:
    """A polyline with points added along its long segments: the outline's smoothing rounds a corner between few points."""
    out = [p[0]]
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n + 1)]
    return out


ASCENT = 1.25                     # the first base line lies this many sizes below the text's top
LINE = 1.75                       # sizes from one base line to the next
TRACK = 0.85                      # typed text sets the glyphs closer than a label: Hershey's side bearings are generous
MIN_GAP = 3.5                     # font units between two glyphs' ink, however close the tracking sets them
STEP = 1.5                        # font units: typed strokes get a point at least this often, so that corners stay sharp


def typeset(source: str, size: float) -> dict:
    """The text tool's ink: {"strokes": [{"points": [[x, y], …], "g": glyph index, "line": n, "span": [a, b]}],
    "width", "height", "top", "lines", "missing"}, in page px from the text's top left corner, y down. A glyph's span is
    the code points of the source it was drawn from (a fraction's bar and a root's sign: the command's); a character with
    no glyph is drawn as a box and listed in `missing`. Base lines are LINE sizes apart, further where a tall line (a
    fraction) would touch the one above; `top` is above 0 when the first line's ink rises over the text's top."""
    toks = typed_tokens(source)
    strokes, missing, widths = [], [], []
    g, base, below = 0, ASCENT * size, None
    for line, (items, width) in enumerate(_lines(toks, size, missing=TOFU, track=TRACK)):
        widths.append(width)
        lo, hi = _extent(items)
        if below is not None:
            base += max(LINE * size, below + hi + 0.1 * size)
        below = -lo
        for i, polys in items:
            kind, name, span = toks[i]
            if kind == "g" and not known(name) and name != " ":
                missing.append(name)
            for p in polys:
                p = _dense(p, STEP * size / 21.0)
                strokes.append({"points": [[round(x, 2), round(base - y, 2)] for x, y in p], "g": g, "line": line, "span": list(span)})
            g += 1
    ys = [q[1] for st in strokes for q in st["points"]]
    height = max((ASCENT + 0.6) * size + base - ASCENT * size, max(ys, default=0))
    return {"strokes": strokes, "width": round(max(widths or [0.0]), 2), "height": round(height, 2),
            "top": round(min(0.0, min(ys, default=0)), 2), "lines": len(widths), "missing": sorted(set(missing))}


def wrapped(source: str, size: float, width: float) -> str:
    """The source with some of its spaces made newlines, so that no line is wider than `width` page px where words allow:
    greedy, never inside $…$, a word longer than the width on a line of its own. Same length as the source, so a glyph's
    span still indexes the source itself."""
    out = list(source)
    start, last_break, i, n = 0, None, 0, len(source)
    math_open = False
    while i < n:
        c = source[i]
        if c == "\n":
            start, last_break = i + 1, None
        elif c == "$" and (i == 0 or source[i - 1] != "\\"):
            math_open = not math_open
        elif c == " " and not math_open:
            line = "".join(out[start:i])
            if last_break is not None and typeset(line, size)["width"] > width:
                out[last_break] = "\n"
                start = last_break + 1
            last_break = i
        i += 1
    if last_break is not None and typeset("".join(out[start:]), size)["width"] > width:
        out[last_break] = "\n"
    return "".join(out)
