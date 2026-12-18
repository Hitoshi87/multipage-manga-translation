import { invoke } from '@tauri-apps/api/core';
import './style.css';
import { mountApp } from './app';

mountApp(document, invoke, localStorage, window);
