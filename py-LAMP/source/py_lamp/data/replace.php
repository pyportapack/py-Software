<?php
/* Parte di py-LAMP (GPL v3 o successiva). Sostituisce gli indirizzi in tutto
   un database, dati serializzati di PHP compresi. Legge da stdin un JSON con
   host, port, user, password, db, pairs [[vecchio, nuovo], ...] e, per lavorare
   su alcune righe, only [tabella, condizione]; scrive un JSON con celle
   cambiate, tabelle, dati serializzati gia' rovinati e avvisi. */
error_reporting(E_ALL & ~E_DEPRECATED); ini_set('display_errors', 'stderr'); ini_set('memory_limit', '-1');

class Ser {
    private $s; private $i = 0; private $f;
    function __construct($s, $f) { $this->s = $s; $this->f = $f; }
    static function run($s, $f) {
        $p = new Ser($s, $f); $out = $p->value();
        if ($p->i !== strlen($s)) throw new Exception('coda');
        return $out;
    }
    private function upto($c) {
        $e = strpos($this->s, $c, $this->i);
        if ($e === false) throw new Exception('fine');
        $v = substr($this->s, $this->i, $e - $this->i); $this->i = $e + 1; return $v;
    }
    private function need($c) {
        if (substr($this->s, $this->i, strlen($c)) !== $c) throw new Exception('atteso ' . $c);
        $this->i += strlen($c);
    }
    private function num() { $n = $this->upto(':'); if (!ctype_digit($n)) throw new Exception('numero'); return (int)$n; }
    private function raw() {
        $n = $this->num(); $this->need('"'); $v = substr($this->s, $this->i, $n);
        if (strlen($v) !== $n) throw new Exception('lunghezza');
        $this->i += $n; $this->need('"'); return $v;
    }
    private function items($n) {
        $out = '{'; $this->need('{');
        for ($k = 0; $k < $n; $k++) $out .= $this->value(true) . $this->value();
        $this->need('}'); return $out . '}';
    }
    private function value($key = false) {
        $t = $this->s[$this->i] ?? ''; $this->i++;
        if ($t === 'N') { $this->need(';'); return 'N;'; }
        $this->need(':');
        switch ($t) {
            case 'b': case 'i': case 'd': case 'r': case 'R': return $t . ':' . $this->upto(';') . ';';
            case 's': $v = $this->raw(); $this->need(';');
                if (!$key) $v = ($this->f)($v);
                return 's:' . strlen($v) . ':"' . $v . '";';
            case 'E': $v = $this->raw(); $this->need(';'); return 'E:' . strlen($v) . ':"' . $v . '";';
            case 'a': $n = $this->num(); return 'a:' . $n . ':' . $this->items($n);
            case 'O': $c = $this->raw(); $this->need(':'); $n = $this->num();
                return 'O:' . strlen($c) . ':"' . $c . '":' . $n . ':' . $this->items($n);
            case 'C': $c = $this->raw(); $this->need(':'); $n = $this->num(); $this->need('{');
                $v = substr($this->s, $this->i, $n); $this->i += $n; $this->need('}');
                return 'C:' . strlen($c) . ':"' . $c . '":' . $n . ':{' . $v . '}';
        }
        throw new Exception('tipo');
    }
}

$in = json_decode(stream_get_contents(STDIN), true);
$from = $to = [];
foreach ($in['pairs'] as [$a, $b]) {
    foreach ([[$a, $b], [str_replace('/', '\\/', $a), str_replace('/', '\\/', $b)],
              [rawurlencode($a), rawurlencode($b)]] as [$x, $y])
        if (!in_array($x, $from, true)) { $from[] = $x; $to[] = $y; }
}
$map = array_combine($from, $to);
$bad = 0;
$change = function ($v) use (&$change, $map, &$bad) {
    $hit = false;
    foreach ($map as $a => $b) if (stripos($v, (string)$a) !== false) { $hit = true; break; }
    if (!$hit) return $v;
    if (preg_match('/^[aOsCE]:\d+:/', $v)) {
        try { return Ser::run($v, $change); } catch (Exception $e) {
            $bad++;
            if (@unserialize($v, ['allowed_classes' => false]) !== false) return $v;    /* PHP li legge: non si rovinano */
        }
    }
    /* il confine evita di cambiare http://sito.test in http://sito.test.it */
    foreach ($map as $a => $b)          /* chi finisce con / o \ ha gia' il suo confine */
        $v = preg_replace_callback('~' . preg_quote($a, '~') . (strpbrk(substr($a, -1), '/\\') ? '' : '(?![\w.-]*\w\.?[a-z]|[\w-])') . '~i', function () use ($b) { return $b; }, $v) ?? $v;
    return $v;
};

if (!empty($in['test'])) { echo json_encode(['out' => array_map($change, $in['test']), 'bad' => $bad]); exit; }

mysqli_report(MYSQLI_REPORT_ERROR | MYSQLI_REPORT_STRICT);
$m = new mysqli($in['host'], $in['user'], $in['password'], $in['db'], $in['port']);
$m->set_charset('utf8mb4'); $m->query("SET SESSION sql_mode='', FOREIGN_KEY_CHECKS=0");
$q = function ($n) { return '`' . str_replace('`', '``', $n) . '`'; };
$cells = 0; $tables = 0; $warn = [];
foreach ($m->query("SHOW FULL TABLES WHERE Table_type='BASE TABLE'")->fetch_all() as [$table]) {
    if (!empty($in['only']) && $table !== $in['only'][0]) continue;
    $text = $pk = [];
    foreach ($m->query('SHOW COLUMNS FROM ' . $q($table))->fetch_all(MYSQLI_ASSOC) as $c) {
        if (preg_match('/^(var)?char|text|^json/i', $c['Type']) && stripos($c['Extra'], 'GENERATED') === false) $text[] = $c['Field'];
        if ($c['Key'] === 'PRI') $pk[] = $c['Field'];
    }
    if (!$text) continue;
    $where = [];
    foreach ($text as $c) foreach ($from as $a)
        $where[] = $q($c) . " LIKE '%" . $m->real_escape_string(addcslashes($a, '\\%_')) . "%'";
    $rows = $m->query('SELECT ' . implode(',', array_map($q, array_unique(array_merge($pk, $text)))) . ' FROM ' . $q($table) . ' WHERE (' . implode(' OR ', $where) . ')' . (empty($in['only']) ? '' : ' AND ' . $in['only'][1]));
    $done = 0; $m->begin_transaction();
    foreach ($rows as $row) {
        $set = [];
        foreach ($text as $c) if ($row[$c] !== null) { $n = $change($row[$c]); if ($n !== $row[$c]) $set[$c] = $n; }
        if (!$set) continue;
        $cond = $pk ? $pk : $text;
        $sql = 'UPDATE ' . $q($table) . ' SET ' . implode(',', array_map(function ($c) use ($q, $m, $set) { return $q($c) . "='" . $m->real_escape_string($set[$c]) . "'"; }, array_keys($set)))
             . ' WHERE ' . implode(' AND ', array_map(function ($c) use ($q, $m, $row) { return $row[$c] === null ? $q($c) . ' IS NULL' : $q($c) . "='" . $m->real_escape_string($row[$c]) . "'"; }, $cond));
        try { $m->query($sql); $cells += count($set); $done++; } catch (mysqli_sql_exception $e) { $warn[] = $table . ': ' . $e->getMessage(); }
    }
    $m->commit(); if ($done) $tables++;
}
echo json_encode(['cells' => $cells, 'tables' => $tables, 'bad' => $bad, 'warnings' => array_slice($warn, 0, 20)]);
