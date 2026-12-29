<?php  // Moodle configuration file

unset($CFG);
global $CFG;
$CFG = new stdClass();

$CFG->dbtype    = '{db_type}';
$CFG->dblibrary = 'native';
$CFG->dbhost    = '{db_host}';
$CFG->dbname    = '{db}';
$CFG->dbuser    = '{db_user}';
$CFG->dbpass    = '{db_password}';
$CFG->prefix    = 'mdl_';
$CFG->dboptions = array (
  'dbpersist' => 0,
  'dbport' => {db_port},
  'dbsocket' => '',
);
if ($CFG->dbtype === 'mysql') {
    $CFG->dbtype = 'mysqli';
}

$CFG->wwwroot   = '{url}';
$CFG->dataroot  = dirname(__DIR__, 2) . '/data/{name}';
$CFG->admin     = 'admin';

$CFG->directorypermissions = 0777;

// Con Mailpit acceso in py-LAMP la posta arriva li', qualunque sia il server impostato.
if (getenv('PYLAMP_MAIL')) {
    $CFG->smtphosts  = getenv('PYLAMP_MAIL');
    $CFG->smtpsecure = '';
    $CFG->smtpuser   = '';
}

require_once(__DIR__ . '/lib/setup.php');
