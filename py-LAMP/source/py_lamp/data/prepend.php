<?php
// Parte di py-LAMP (GPL v3 o successiva). PHP esegue questo file prima di ogni
// pagina: con Mailpit acceso WordPress gli manda la posta anche se un plugin ha
// impostato un altro server SMTP; se il sito lo chiede (PYLAMP_NO_UPDATE) non
// si aggiorna da solo; la cartella provvisoria e' sua (PYLAMP_TMP). I file del
// sito non cambiano.
if (!isset($GLOBALS['wp_filter'])) {
    $pylamp = array();
    if (getenv('PYLAMP_MAIL')) {
        $pylamp['phpmailer_init'] = array(PHP_INT_MAX => array(
            'pylamp_mail' => array('accepted_args' => 1, 'function' => function ($m) {
                $m->isSMTP();
                $m->Host = '127.0.0.1';
                $m->Port = (int) ini_get('smtp_port');
                $m->SMTPAuth = false;
                $m->SMTPAutoTLS = false;
                $m->SMTPSecure = '';
            })));
    }
    if (getenv('PYLAMP_NO_UPDATE')) {
        $pylamp['automatic_updater_disabled'] = array(PHP_INT_MAX => array(
            'pylamp_update' => array('accepted_args' => 1, 'function' => function ($off) {
                return true;
            })));
    }
    if ($pylamp) {
        $GLOBALS['wp_filter'] = $pylamp;
    }
    unset($pylamp);
}
if (getenv('PYLAMP_TMP') && !defined('WP_TEMP_DIR')) {
    define('WP_TEMP_DIR', getenv('PYLAMP_TMP'));
}
